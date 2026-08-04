"""
app.py — Jira → HTML Dashboard connector UI.

Usage:
    python app.py

Serves a single-page UI at http://localhost:8080. The whole flow happens in the
browser:

    1. Click "Connect to Jira" — the app runs the Atlassian OAuth flow and
       catches the callback on http://localhost:8080/callback (same server).
    2. The app looks up your cloudId and lists your Jira projects in a dropdown.
    3. Pick a project and click "Generate Dashboard" — dashboard.html is written
       to the project root.

Tokens (access + refresh) and the cloudId are kept in module-level memory and
also written to .env, so restarting the app does not require re-authenticating.
If a Jira call returns 401, the app refreshes the token and retries once; if that
fails it falls back to the "Connect to Jira" button.

The OAuth crypto/HTTP lives in auth_helper.py (shared with
scripts/get_jira_token.py). ATLASSIAN_CLIENT_ID / ATLASSIAN_CLIENT_SECRET are
one-time developer setup and are read from .env.
"""

import html
import http.server
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup — before any connector imports
# ---------------------------------------------------------------------------
_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "connector"))
sys.path.insert(0, str(_ROOT / "connector" / "adapters"))


# ---------------------------------------------------------------------------
# Load .env before importing connector modules.
# jira_reader reads _JIRA_OAUTH_TOKEN / _JIRA_CLOUD_ID at module level, so
# the env must be populated first.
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


_load_dotenv()

import auth_helper        # noqa: E402 — shared OAuth logic
import jira_reader        # noqa: E402 — must follow _load_dotenv()
import uds                # noqa: E402
from html_writer import write_html  # noqa: E402


# ---------------------------------------------------------------------------
# Auth state (module-level, in memory).
# Seeded from .env so a restart doesn't force re-authentication.
# ---------------------------------------------------------------------------
_auth = {
    "access_token":  os.environ.get("JIRA_OAUTH_TOKEN") or None,
    "refresh_token": os.environ.get("JIRA_REFRESH_TOKEN") or None,
    "cloud_id":      os.environ.get("JIRA_CLOUD_ID") or None,
    "site_url":      None,   # nice-to-have for dashboard links; not persisted
}

# Transient PKCE/CSRF state — only populated between /auth/start and /callback.
_pending_oauth = {"verifier": None, "state": None}

_PLACEHOLDERS = {"", "your_client_id_here", "your_client_secret_here",
                 "your_oauth_token_here"}


class ReauthRequired(Exception):
    """Raised when a Jira call can't be authorized even after a refresh attempt."""


# ---------------------------------------------------------------------------
# Developer credentials (one-time .env setup, not part of the user flow)
# ---------------------------------------------------------------------------
def _client_creds():
    """Return (client_id, client_secret), or ('', '') if not usably configured."""
    cid = os.environ.get("ATLASSIAN_CLIENT_ID", "").strip()
    csecret = os.environ.get("ATLASSIAN_CLIENT_SECRET", "").strip()
    if cid in _PLACEHOLDERS or csecret in _PLACEHOLDERS:
        return "", ""
    return cid, csecret


def _redirect_uri():
    return f"http://localhost:{_PORT}/callback"


# ---------------------------------------------------------------------------
# .env persistence — update matching keys in place, append new ones, utf-8.
# ---------------------------------------------------------------------------
def _write_env(updates):
    env_path = _ROOT / ".env"
    lines = []
    if env_path.exists():
        with env_path.open(encoding="utf-8") as f:
            lines = f.read().splitlines()

    remaining = dict(updates)
    out = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in remaining:
                out.append(f"{key}={remaining.pop(key)}")
                continue
        out.append(line)
    for key, value in remaining.items():
        out.append(f"{key}={value}")

    with env_path.open("w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def _apply_tokens_to_reader():
    """Push current tokens into jira_reader's module-level state.

    jira_reader captures these at import time; we overwrite the attributes so
    live reads use the freshest token without touching that file or restarting.
    """
    jira_reader._JIRA_OAUTH_TOKEN = _auth["access_token"] or ""
    jira_reader._JIRA_CLOUD_ID = _auth["cloud_id"] or ""
    if _auth["cloud_id"]:
        jira_reader._JIRA_BASE_URL = (
            f"https://api.atlassian.com/ex/jira/{_auth['cloud_id']}/rest/api/3"
        )


def _persist_auth():
    """Apply tokens to the reader and write them through to .env."""
    _apply_tokens_to_reader()
    _write_env({
        "JIRA_OAUTH_TOKEN":   _auth["access_token"] or "",
        "JIRA_REFRESH_TOKEN": _auth["refresh_token"] or "",
        "JIRA_CLOUD_ID":      _auth["cloud_id"] or "",
    })


# ---------------------------------------------------------------------------
# Token refresh
# ---------------------------------------------------------------------------
def _refresh_tokens():
    """Try to refresh the access token. Returns True on success.

    On success, updates _auth (Atlassian rotates the refresh token, so we store
    whatever comes back), the reader, and .env.
    """
    cid, csecret = _client_creds()
    if not _auth["refresh_token"] or not cid or not csecret:
        return False
    try:
        tokens = auth_helper.refresh_access_token(_auth["refresh_token"], cid, csecret)
    except Exception as exc:
        print(f"[auth] refresh failed: {exc}")
        return False

    access = tokens.get("access_token")
    if not access:
        print(f"[auth] refresh returned no access_token: {tokens}")
        return False

    _auth["access_token"] = access
    if tokens.get("refresh_token"):
        _auth["refresh_token"] = tokens["refresh_token"]
    _persist_auth()
    print("[auth] access token refreshed")
    return True


# ---------------------------------------------------------------------------
# Jira REST helpers (used for the project list; refresh-and-retry once on 401)
# ---------------------------------------------------------------------------
def _get_json(url, token):
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


def _jira_api_get(path):
    """GET a /rest/api/3 path on the authenticated cloud.

    Refreshes and retries once on 401. Raises ReauthRequired if there is no
    token or the refresh doesn't resolve the 401 (and clears the in-memory
    access token so the UI falls back to the Connect button).
    """
    if not _auth["access_token"] or not _auth["cloud_id"]:
        raise ReauthRequired("Not authenticated.")

    url = f"https://api.atlassian.com/ex/jira/{_auth['cloud_id']}/rest/api/3{path}"
    try:
        return _get_json(url, _auth["access_token"])
    except urllib.error.HTTPError as exc:
        if exc.code != 401:
            raise
        # 401 → try one refresh + retry
        if _refresh_tokens():
            try:
                return _get_json(url, _auth["access_token"])
            except urllib.error.HTTPError as exc2:
                if exc2.code == 401:
                    _auth["access_token"] = None
                    raise ReauthRequired("Still unauthorized after refresh.") from exc2
                raise
        _auth["access_token"] = None
        raise ReauthRequired("Token expired and refresh failed.") from exc


def _list_projects():
    """Return [{'key':..., 'name':...}, ...] for the authenticated user."""
    data = _jira_api_get("/project")
    projects = []
    for p in data:
        key = p.get("key")
        if key:
            projects.append({"key": key, "name": p.get("name") or key})
    return projects


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------
def _parse_board_url(url):
    """Return (project_key, site) from a Jira board URL.

    Handles .../projects/KEY/boards and .../projects/KEY/list variants.
    """
    parsed = urllib.parse.urlparse(url)
    site = parsed.netloc
    if not site:
        raise ValueError(f"Not a valid URL: {url!r}")

    parts = [p for p in parsed.path.split("/") if p]
    try:
        idx = parts.index("projects")
        project_key = parts[idx + 1]
    except (ValueError, IndexError):
        raise ValueError(
            "Cannot find a project key in the URL. "
            f"Expected .../projects/KEY/... but got: {url!r}"
        )

    if not project_key:
        raise ValueError(f"Empty project key extracted from URL: {url!r}")

    return project_key.upper(), site


def run_pipeline(project_key, source_url=None):
    """Fetch issues → normalize to UDS → write dashboard.html.

    Returns (output_path, issue_count, project_key).
    """
    jql = f"project = {project_key} ORDER BY updated DESC"

    raw_issues = jira_reader.read_issues(jql, live=True)

    meta = uds.build_meta(
        source_system="jira",
        source_url=source_url,
    )
    project = uds.build_project(
        id=project_key,
        name=project_key,
        key=project_key,
        url=source_url,
    )
    normalized = [uds.build_issue(raw) for raw in raw_issues]
    uds_instance = uds.build_uds(meta, project, normalized)

    output_path = write_html(uds_instance)
    return output_path, len(raw_issues), project_key


def _generate(project_key, source_url):
    """Run the pipeline, refreshing and retrying once if Jira returns 401.

    jira_reader raises RuntimeError('Jira API error 401: ...') on an expired
    token (we can't change that module), so we detect the 401 by message and
    handle the refresh here.
    """
    try:
        return run_pipeline(project_key, source_url)
    except RuntimeError as exc:
        if "Jira API error 401" not in str(exc):
            raise
        if not _refresh_tokens():
            _auth["access_token"] = None
            raise ReauthRequired("Token expired and refresh failed.") from exc
        try:
            return run_pipeline(project_key, source_url)
        except RuntimeError as exc2:
            if "Jira API error 401" in str(exc2):
                _auth["access_token"] = None
                raise ReauthRequired("Still unauthorized after refresh.") from exc2
            raise


# ---------------------------------------------------------------------------
# Page rendering — one shared style/shell, three body states.
# ---------------------------------------------------------------------------
_STYLE = """
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
      background: #f8fafc;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 24px;
    }
    .card {
      background: #fff;
      border: 1px solid #e2e8f0;
      border-radius: 16px;
      padding: 48px 40px;
      width: 100%;
      max-width: 520px;
      box-shadow: 0 4px 24px rgba(0,0,0,.07);
    }
    .icon {
      width: 44px; height: 44px; border-radius: 12px;
      background: #7c3aed;
      display: flex; align-items: center; justify-content: center;
      margin-bottom: 24px;
    }
    .icon svg {
      width: 22px; height: 22px;
      fill: none; stroke: #fff; stroke-width: 2.2;
      stroke-linecap: round; stroke-linejoin: round;
    }
    h1 { font-size: 1.35rem; font-weight: 700; color: #0f172a; margin-bottom: 6px; }
    .sub { font-size: 0.88rem; color: #64748b; line-height: 1.55; margin-bottom: 32px; }
    .sub code {
      font-family: 'SF Mono', ui-monospace, monospace;
      font-size: 0.82rem; background: #f1f5f9;
      padding: 1px 5px; border-radius: 4px; color: #475569;
    }
    label {
      display: block; font-size: 0.75rem; font-weight: 700;
      color: #475569; text-transform: uppercase; letter-spacing: .06em;
      margin-bottom: 8px;
    }
    input, select {
      width: 100%; padding: 11px 14px;
      border: 1.5px solid #e2e8f0; border-radius: 8px;
      font-size: 0.92rem; color: #1e293b; background: #fff;
      outline: none; transition: border-color 0.15s, box-shadow 0.15s;
      margin-bottom: 14px;
    }
    select { cursor: pointer; }
    input:focus, select:focus {
      border-color: #7c3aed;
      box-shadow: 0 0 0 3px rgba(124,58,237,.1);
    }
    select:disabled { color: #94a3b8; background: #f8fafc; cursor: default; }
    input::placeholder { color: #94a3b8; }
    button {
      width: 100%; padding: 12px;
      background: #7c3aed; color: #fff;
      border: none; border-radius: 8px;
      font-size: 0.92rem; font-weight: 600; letter-spacing: .01em;
      cursor: pointer; transition: background 0.15s;
      display: flex; align-items: center; justify-content: center; gap: 8px;
    }
    button:hover:not(:disabled) { background: #6d28d9; }
    button:disabled { opacity: 0.6; cursor: not-allowed; }
    button svg {
      width: 16px; height: 16px;
      fill: none; stroke: currentColor; stroke-width: 2;
      stroke-linecap: round; stroke-linejoin: round;
    }
    button.secondary {
      background: #fff; color: #7c3aed; border: 1.5px solid #ddd6fe;
    }
    button.secondary:hover:not(:disabled) { background: #f5f3ff; }
    a.view-dashboard {
      display: flex; align-items: center; justify-content: center;
      width: 100%; padding: 12px; margin-top: 12px;
      background: #fff; color: #7c3aed; border: 1.5px solid #ddd6fe;
      border-radius: 8px; font-size: 0.92rem; font-weight: 600;
      letter-spacing: .01em; text-decoration: none;
      transition: background 0.15s;
    }
    a.view-dashboard:hover { background: #f5f3ff; }
    .disconnect-row { text-align: center; margin-top: 22px; }
    a.disconnect-link {
      font-size: 0.78rem; color: #94a3b8; text-decoration: none;
      cursor: pointer; transition: color 0.12s;
    }
    a.disconnect-link:hover { color: #7c3aed; text-decoration: underline; }
    .divider {
      display: flex; align-items: center; text-align: center;
      color: #94a3b8; font-size: 0.72rem; text-transform: uppercase;
      letter-spacing: .06em; margin: 26px 0 16px;
    }
    .divider::before, .divider::after {
      content: ""; flex: 1; height: 1px; background: #e2e8f0;
    }
    .divider span { padding: 0 12px; }
    .status {
      margin-top: 18px; padding: 13px 15px;
      border-radius: 8px; font-size: 0.88rem; line-height: 1.5;
    }
    .status.hidden { display: none; }
    .status.loading {
      background: #f5f3ff; border: 1px solid #ddd6fe; color: #6d28d9;
      display: flex; align-items: center; gap: 10px;
    }
    .status.success { background: #f0fdf4; border: 1px solid #bbf7d0; color: #15803d; }
    .status.error   { background: #fef2f2; border: 1px solid #fecaca; color: #b91c1c; }
    .status.info    { background: #f5f3ff; border: 1px solid #ddd6fe; color: #6d28d9; }
    .spinner {
      width: 15px; height: 15px; flex-shrink: 0;
      border: 2px solid #c4b5fd; border-top-color: #7c3aed;
      border-radius: 50%;
      animation: spin 0.65s linear infinite;
    }
    @keyframes spin { to { transform: rotate(360deg); } }
"""

_HEAD = (
    "<!DOCTYPE html>\n"
    '<html lang="en">\n'
    "<head>\n"
    '  <meta charset="UTF-8">\n'
    '  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
    "  <title>Jira Dashboard Connector</title>\n"
    "  <style>" + _STYLE + "</style>\n"
    "</head>\n"
)

_ZAP_ICON = (
    '<div class="icon">'
    '<svg viewBox="0 0 24 24"><polyline points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>'
    "</div>"
)


def _wrap(card_inner, script=""):
    script_tag = f"<script>{script}</script>" if script else ""
    return (
        _HEAD
        + "<body>\n"
        + '<div class="card">' + card_inner + "</div>\n"
        + script_tag
        + "\n</body>\n</html>"
    )


# --- State 1: developer credentials missing ---------------------------------
_CONFIG_BODY = (
    _ZAP_ICON
    + "<h1>Setup needed</h1>"
    + '<p class="sub">This connector needs an Atlassian OAuth app before it can run. '
      "This is a one-time developer step.</p>"
    + '<div class="status error">'
      "Missing <code>ATLASSIAN_CLIENT_ID</code> and/or <code>ATLASSIAN_CLIENT_SECRET</code> "
      "in your <code>.env</code> file.<br><br>"
      "1. Register an OAuth 2.0 app at "
      "<code>developer.atlassian.com/console/myapps</code><br>"
      "2. Add its callback URL: <code>http://localhost:8080/callback</code><br>"
      "3. Put both values in <code>.env</code> at the project root<br>"
      "4. Restart <code>python app.py</code>"
      "</div>"
)


# --- State 2: not authenticated ---------------------------------------------
_CONNECT_BODY = (
    _ZAP_ICON
    + "<h1>Jira Dashboard Connector</h1>"
    + '<p class="sub">Connect your Atlassian account to load your Jira projects and '
      "generate a <code>dashboard.html</code>.</p>"
    + "<button onclick=\"location.href='/auth/start'\">"
      '<svg viewBox="0 0 24 24">'
      '<path d="M10 13a5 5 0 0 0 7.07 0l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>'
      '<path d="M14 11a5 5 0 0 0-7.07 0l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>'
      "</svg>Connect to Jira</button>"
)


# --- State 3: authenticated -------------------------------------------------
_AUTHED_BODY = (
    _ZAP_ICON
    + "<h1>Jira Dashboard Connector</h1>"
    + '<p class="sub">Pick a project and generate its '
      "<code>dashboard.html</code>. It will be written to the project root.</p>"
    + '<label for="project-select">Project</label>'
      '<select id="project-select" disabled>'
      "<option>Loading projects…</option></select>"
    + '<button id="btn" onclick="generate()">Generate Dashboard</button>'
    + '<div class="divider"><span>or paste a board URL</span></div>'
    + '<label for="url-input">Jira Board URL (fallback)</label>'
      '<input id="url-input" type="url" '
      'placeholder="https://yoursite.atlassian.net/jira/software/projects/KEY/boards" '
      'autocomplete="off" spellcheck="false" />'
    + '<button id="btn-url" class="secondary" onclick="generateFromUrl()">'
      "Generate from URL</button>"
    + '<div id="status" class="status hidden"></div>'
    + '<div class="disconnect-row">'
      '<a href="#" class="disconnect-link" onclick="disconnect(event)">Disconnect</a>'
      "</div>"
)

_AUTHED_SCRIPT = """
    async function loadProjects() {
      const sel = document.getElementById('project-select');
      try {
        const resp = await fetch('/api/projects');
        const data = await resp.json();
        if (data.reauth) { location.reload(); return; }
        if (data.error) {
          sel.innerHTML = '<option value="">Could not load projects</option>';
          showStatus('error', 'Could not load projects: ' + data.error +
            ' — use the board URL fallback below.');
          return;
        }
        const projects = data.projects || [];
        if (!projects.length) {
          sel.innerHTML = '<option value="">No projects found</option>';
          return;
        }
        sel.innerHTML = '';
        projects.forEach(function (p) {
          const o = document.createElement('option');
          o.value = p.key;
          o.textContent = p.name + ' (' + p.key + ')';
          sel.appendChild(o);
        });
        sel.disabled = false;
      } catch (e) {
        sel.innerHTML = '<option value="">Could not load projects</option>';
        showStatus('error', 'Could not load projects: ' + e.message +
          ' — use the board URL fallback below.');
      }
    }

    async function postGenerate(payload) {
      const btn = document.getElementById('btn');
      const btn2 = document.getElementById('btn-url');
      btn.disabled = true; btn2.disabled = true;
      showLoading('Fetching issues and building dashboard…');
      try {
        const resp = await fetch('/generate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (data.reauth) {
          showStatus('error', 'Session expired — reconnecting…');
          setTimeout(function () { location.reload(); }, 1500);
          return;
        }
        if (data.success) {
          showSuccess(data.message);
        } else {
          showStatus('error', 'Error: ' + data.error);
        }
      } catch (e) {
        showStatus('error', 'Network error: ' + e.message);
      } finally {
        btn.disabled = false; btn2.disabled = false;
      }
    }

    function generate() {
      const sel = document.getElementById('project-select');
      const key = sel.value;
      if (!key) { showStatus('error', 'Please pick a project (or use the board URL fallback).'); return; }
      postGenerate({ project_key: key });
    }

    function generateFromUrl() {
      const url = document.getElementById('url-input').value.trim();
      if (!url) { showStatus('error', 'Please enter a Jira board URL.'); return; }
      postGenerate({ url: url });
    }

    function showLoading(text) {
      const el = document.getElementById('status');
      el.className = 'status loading';
      el.innerHTML = '<div class="spinner"></div><span></span>';
      el.querySelector('span').textContent = text;
    }

    function showStatus(type, text) {
      const el = document.getElementById('status');
      el.className = 'status ' + type;
      el.textContent = text;
    }

    function showSuccess(text) {
      const el = document.getElementById('status');
      el.className = 'status success';
      el.innerHTML = '';
      const msg = document.createElement('div');
      msg.textContent = '✓ ' + text;
      const link = document.createElement('a');
      link.className = 'view-dashboard';
      link.href = '/dashboard';
      link.target = '_blank';
      link.rel = 'noopener';
      link.textContent = 'View dashboard';
      el.appendChild(msg);
      el.appendChild(link);
    }

    async function disconnect(e) {
      e.preventDefault();
      try {
        await fetch('/auth/disconnect', { method: 'POST' });
      } catch (err) {
        // ignore — reload lands on the Connect screen regardless
      }
      location.reload();
    }

    document.addEventListener('DOMContentLoaded', function () {
      loadProjects();
      document.getElementById('url-input').addEventListener('keydown', function (e) {
        if (e.key === 'Enter') generateFromUrl();
      });
    });
"""


def _callback_error_page(error, description):
    safe_err = html.escape(str(error))
    safe_desc = html.escape(str(description))
    body = (
        _ZAP_ICON
        + "<h1>Couldn't connect</h1>"
        + '<p class="sub">The Atlassian authorization didn\'t complete.</p>'
        + '<div class="status error"><strong>' + safe_err + "</strong>"
        + (("<br><br>" + safe_desc) if safe_desc else "")
        + "</div>"
        + '<div style="height:16px"></div>'
        + "<button onclick=\"location.href='/auth/start'\">Try again</button>"
    )
    return _wrap(body)


def _render_index():
    """Pick the page state based on config + auth."""
    cid, csecret = _client_creds()
    if not cid or not csecret:
        return _wrap(_CONFIG_BODY)
    if not _auth["access_token"]:
        return _wrap(_CONNECT_BODY)
    return _wrap(_AUTHED_BODY, _AUTHED_SCRIPT)


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------
class _Handler(http.server.BaseHTTPRequestHandler):
    # --- response helpers ---------------------------------------------------
    def _send_html(self, html_text, code=200):
        body = html_text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # --- routing ------------------------------------------------------------
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", ""):
            self._send_html(_render_index())
        elif path == "/auth/start":
            self._handle_auth_start()
        elif path == "/callback":
            self._handle_callback()
        elif path == "/api/projects":
            self._handle_projects()
        elif path == "/dashboard":
            self._handle_dashboard()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/generate":
            self._handle_generate()
        elif path == "/auth/disconnect":
            self._handle_disconnect()
        else:
            self.send_response(404)
            self.end_headers()

    # --- handlers -----------------------------------------------------------
    def _handle_auth_start(self):
        cid, csecret = _client_creds()
        if not cid or not csecret:
            self._redirect("/")
            return
        verifier, challenge = auth_helper.pkce_pair()
        state = auth_helper.new_state()
        _pending_oauth["verifier"] = verifier
        _pending_oauth["state"] = state
        url = auth_helper.build_authorize_url(cid, _redirect_uri(), state, challenge)
        print("[auth] starting OAuth — redirecting to Atlassian consent")
        self._redirect(url)

    def _handle_callback(self):
        params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))

        if "error" in params:
            self._send_html(_callback_error_page(
                params["error"], params.get("error_description", "")))
            return
        if not params.get("state") or params.get("state") != _pending_oauth.get("state"):
            self._send_html(_callback_error_page(
                "state_mismatch",
                "State did not match — possible CSRF. Please try connecting again."))
            return
        code = params.get("code")
        if not code:
            self._send_html(_callback_error_page(
                "no_code", "No authorization code was returned."))
            return

        cid, csecret = _client_creds()
        try:
            tokens = auth_helper.exchange_code(
                code, _pending_oauth["verifier"], cid, csecret, _redirect_uri())
        except Exception as exc:
            self._send_html(_callback_error_page("token_exchange_failed", str(exc)))
            return

        access = tokens.get("access_token")
        refresh = tokens.get("refresh_token")
        if not access:
            self._send_html(_callback_error_page(
                "token_exchange_failed", f"No access token returned: {tokens}"))
            return

        try:
            sites = auth_helper.get_accessible_resources(access)
        except Exception as exc:
            self._send_html(_callback_error_page("accessible_resources_failed", str(exc)))
            return
        if not sites:
            self._send_html(_callback_error_page(
                "no_sites",
                "No accessible Atlassian sites for this account. Make sure the "
                "app was granted the read:jira-work scope."))
            return

        site = sites[0]
        if len(sites) > 1:
            names = ", ".join(s.get("name", "?") for s in sites)
            print(f"[auth] {len(sites)} accessible sites ({names}); using the first")
        print(f"[auth] using site: {site.get('name')} ({site.get('url')}) "
              f"-> cloudId {site.get('id')}")

        _auth["access_token"] = access
        _auth["refresh_token"] = refresh
        _auth["cloud_id"] = site.get("id")
        _auth["site_url"] = site.get("url")
        _pending_oauth["verifier"] = None
        _pending_oauth["state"] = None
        _persist_auth()
        print("[auth] authenticated; tokens written to .env")

        self._redirect("/")

    def _handle_projects(self):
        try:
            projects = _list_projects()
        except ReauthRequired:
            self._send_json({"reauth": True})
            return
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")
            self._send_json({"error": f"Jira API error {exc.code}: {body}"})
            return
        except Exception as exc:
            self._send_json({"error": str(exc)})
            return
        self._send_json({"projects": projects})

    def _handle_generate(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw)
            project_key = (data.get("project_key") or "").strip()
            board_url = (data.get("url") or "").strip()

            if project_key:
                key = project_key.upper()
                source_url = _auth.get("site_url")
            elif board_url:
                key, _site = _parse_board_url(board_url)
                source_url = board_url
            else:
                raise ValueError("No project selected and no board URL provided.")

            output_path, count, key = _generate(key, source_url)
            noun = "issue" if count == 1 else "issues"
            result = {
                "success": True,
                "message": (
                    f"dashboard.html generated — {count} {noun} from project {key}."
                ),
                "path": str(output_path),
            }
        except ReauthRequired as exc:
            result = {"reauth": True, "error": str(exc)}
        except Exception as exc:
            result = {"success": False, "error": str(exc)}

        self._send_json(result)

    def _handle_dashboard(self):
        path = _ROOT / "dashboard.html"
        if not path.exists():
            msg = b"No dashboard yet - generate one first."
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return
        body = path.read_text(encoding="utf-8").encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _handle_disconnect(self):
        _auth["access_token"] = None
        _auth["refresh_token"] = None
        _auth["cloud_id"] = None
        _auth["site_url"] = None
        # Drop any half-finished OAuth handshake so a stale PKCE pair can't
        # linger into the next connect attempt.
        _pending_oauth["verifier"] = None
        _pending_oauth["state"] = None
        # Reuse _persist_auth: resets jira_reader and writes the JIRA_* keys
        # back to .env as empty strings (values are now None).
        _persist_auth()
        print("[auth] disconnected; cleared tokens from memory and .env")
        self._send_json({"success": True})

    def log_message(self, fmt, *args):
        pass  # suppress per-request noise; pipeline prints its own progress


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
_PORT = int(os.environ.get("APP_PORT", "8080"))


def main():
    # Keep the reader's token in sync with our seeded state at startup.
    _apply_tokens_to_reader()

    server = http.server.HTTPServer(("127.0.0.1", _PORT), _Handler)
    print(f"Connector UI -> http://localhost:{_PORT}")
    if not all(_client_creds()):
        print("  ! ATLASSIAN_CLIENT_ID / ATLASSIAN_CLIENT_SECRET not set — "
              "the page will explain the one-time setup.")
    elif _auth["access_token"]:
        print("  Authenticated from .env — projects will load automatically.")
    else:
        print("  Not authenticated — open the page and click 'Connect to Jira'.")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()
