"""
get_jira_token.py — Fetch an Atlassian OAuth 2.1 access token via Authorization Code + PKCE.

Usage:
    python scripts/get_jira_token.py               # full OAuth flow → prints access token
    python scripts/get_jira_token.py --resources   # print accessible Atlassian sites + cloudIds

Reads ATLASSIAN_CLIENT_ID and ATLASSIAN_CLIENT_SECRET from .env in the project root.
Opens a browser for the Atlassian consent screen, catches the callback on
http://localhost:8000/callback, exchanges the code for tokens, and prints the
access token so you can paste it into .env as JIRA_OAUTH_TOKEN.

--resources uses the JIRA_OAUTH_TOKEN already in .env to call the accessible-resources
endpoint and print the cloudId UUID for each site. Use this when the MCP returns
"having trouble completing this action" — the cloudId must be the UUID, not the hostname.

The OAuth crypto and HTTP calls live in auth_helper.py (project root), shared with
app.py. This script owns only the local callback server and the CLI output.
"""

import http.server
import os
import sys
import urllib.error
import urllib.parse
import webbrowser
from pathlib import Path

# Project root on the path so we can import the shared auth helper.
_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import auth_helper  # noqa: E402 — must follow sys.path setup


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
REDIRECT_URI = "http://localhost:8000/callback"
PORT = 8000


# ---------------------------------------------------------------------------
# Load .env from project root (no external deps required)
# ---------------------------------------------------------------------------
def _load_dotenv():
    env_path = _ROOT / ".env"
    if not env_path.exists():
        return
    with env_path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


# ---------------------------------------------------------------------------
# Local callback server
# ---------------------------------------------------------------------------
class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    """Handles exactly one GET to /callback, stores the query params, then shuts down."""

    result: dict = {}

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/callback":
            self.send_response(404)
            self.end_headers()
            return

        params = dict(urllib.parse.parse_qsl(parsed.query))
        _CallbackHandler.result = params

        body = b"<html><body><h2>Authorization complete.</h2><p>You can close this tab.</p></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

        # Signal the server loop to stop after this request.
        self.server._done = True

    def log_message(self, fmt, *args):
        pass  # suppress access log noise


def _wait_for_callback():
    server = http.server.HTTPServer(("127.0.0.1", PORT), _CallbackHandler)
    server._done = False
    while not server._done:
        server.handle_request()
    server.server_close()
    return _CallbackHandler.result


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    _load_dotenv()

    client_id = os.environ.get("ATLASSIAN_CLIENT_ID", "")
    client_secret = os.environ.get("ATLASSIAN_CLIENT_SECRET", "")

    if not client_id or client_id == "your_client_id_here":
        raise SystemExit(
            "ATLASSIAN_CLIENT_ID is not set.\n"
            "Register an OAuth 2.0 app at https://developer.atlassian.com/console/myapps/\n"
            "and add ATLASSIAN_CLIENT_ID / ATLASSIAN_CLIENT_SECRET to your .env file."
        )
    if not client_secret or client_secret == "your_client_secret_here":
        raise SystemExit(
            "ATLASSIAN_CLIENT_SECRET is not set.\n"
            "Add it to your .env file (same app as ATLASSIAN_CLIENT_ID)."
        )

    verifier, challenge = auth_helper.pkce_pair()
    state = auth_helper.new_state()
    auth_url = auth_helper.build_authorize_url(client_id, REDIRECT_URI, state, challenge)

    print(f"Opening browser for Atlassian consent...\n{auth_url}\n")
    print(f"Waiting for callback on {REDIRECT_URI} ...")
    webbrowser.open(auth_url)

    callback = _wait_for_callback()

    if "error" in callback:
        raise SystemExit(f"OAuth error: {callback['error']} — {callback.get('error_description', '')}")

    if callback.get("state") != state:
        raise SystemExit("State mismatch — possible CSRF. Aborting.")

    code = callback.get("code")
    if not code:
        raise SystemExit(f"No code in callback: {callback}")

    print("Exchanging code for tokens...")
    tokens = auth_helper.exchange_code(code, verifier, client_id, client_secret, REDIRECT_URI)

    access_token = tokens.get("access_token")
    refresh_token = tokens.get("refresh_token")
    expires_in = tokens.get("expires_in")

    if not access_token:
        raise SystemExit(f"Token exchange failed: {tokens}")

    print("\n--- SUCCESS ---")
    print(f"\nJIRA_OAUTH_TOKEN={access_token}")
    if refresh_token:
        print(f"\nRefresh token (store securely for later renewal):\n{refresh_token}")
    if expires_in:
        print(f"\nAccess token expires in {expires_in}s (~{expires_in // 60} minutes).")
    print("\nPaste the JIRA_OAUTH_TOKEN line above into your .env file.")


# ---------------------------------------------------------------------------
# Accessible resources (cloudId lookup)
# ---------------------------------------------------------------------------
def print_accessible_resources():
    """Hit the accessible-resources endpoint with JIRA_OAUTH_TOKEN from .env.

    Prints each site's id (the UUID cloudId), name, and url so you can identify
    which one to pass to the Jira MCP. The MCP requires the UUID, not the hostname.

    Run:
        python scripts/get_jira_token.py --resources
    """
    _load_dotenv()

    token = os.environ.get("JIRA_OAUTH_TOKEN", "")
    if not token or token == "your_oauth_token_here":
        raise SystemExit(
            "JIRA_OAUTH_TOKEN is not set in .env.\n"
            "Run  python scripts/get_jira_token.py  first to obtain one."
        )

    try:
        sites = auth_helper.get_accessible_resources(token)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        raise SystemExit(f"HTTP {exc.code} from accessible-resources: {body}") from exc

    if not sites:
        print("No accessible sites returned. Make sure the token was issued with the "
              "read:jira-work scope and has not expired.")
        return

    print(f"\nFound {len(sites)} accessible site(s):\n")
    for site in sites:
        print(f"  name : {site.get('name')}")
        print(f"  url  : {site.get('url')}")
        print(f"  id   : {site.get('id')}   <-- this is the cloudId UUID")
        scopes = site.get("scopes", [])
        if scopes:
            print(f"  scopes granted: {', '.join(scopes)}")
        print()

    print("Use the 'id' value above as the cloudId in your Jira MCP configuration.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    if "--resources" in sys.argv:
        print_accessible_resources()
    else:
        main()
