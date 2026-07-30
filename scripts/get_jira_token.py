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
"""

import base64
import hashlib
import http.server
import json
import os
import secrets
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
REDIRECT_URI = "http://localhost:8000/callback"
AUTH_URL = "https://auth.atlassian.com/authorize"
TOKEN_URL = "https://auth.atlassian.com/oauth/token"
SCOPES = "read:jira-work read:jira-user offline_access"
PORT = 8000


# ---------------------------------------------------------------------------
# Load .env from project root (no external deps required)
# ---------------------------------------------------------------------------
def _load_dotenv():
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    with env_path.open() as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


# ---------------------------------------------------------------------------
# PKCE helpers
# ---------------------------------------------------------------------------
def _pkce_pair():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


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
# Token exchange
# ---------------------------------------------------------------------------
def _exchange_code(code, verifier, client_id, client_secret):
    payload = json.dumps({
        "grant_type": "authorization_code",
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "code_verifier": verifier,
    }).encode()

    req = urllib.request.Request(
        TOKEN_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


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

    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(16)

    params = {
        "audience": "api.atlassian.com",
        "client_id": client_id,
        "scope": SCOPES,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_url = f"{AUTH_URL}?{urllib.parse.urlencode(params)}"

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
    tokens = _exchange_code(code, verifier, client_id, client_secret)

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

    req = urllib.request.Request(
        "https://api.atlassian.com/oauth/token/accessible-resources",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req) as resp:
            sites = json.loads(resp.read())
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
    import sys
    if "--resources" in sys.argv:
        print_accessible_resources()
    else:
        main()
