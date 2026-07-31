"""
app.py — Jira → HTML Dashboard connector UI.

Usage:
    python app.py

Serves a single-page UI at http://localhost:8080. Paste a Jira board URL,
click Generate, and dashboard.html is written to the project root.
"""

import http.server
import json
import os
import sys
import urllib.parse
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup — before any connector imports
# ---------------------------------------------------------------------------
_ROOT = Path(__file__).resolve().parent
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
    with env_path.open() as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()

import jira_reader          # noqa: E402 — must follow _load_dotenv()
import uds                  # noqa: E402
from html_writer import write_html  # noqa: E402


# ---------------------------------------------------------------------------
# Single-page UI
# ---------------------------------------------------------------------------
_PAGE_HTML = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Jira Dashboard Connector</title>
  <style>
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
    input {
      width: 100%; padding: 11px 14px;
      border: 1.5px solid #e2e8f0; border-radius: 8px;
      font-size: 0.92rem; color: #1e293b; background: #fff;
      outline: none; transition: border-color 0.15s, box-shadow 0.15s;
      margin-bottom: 14px;
    }
    input:focus {
      border-color: #7c3aed;
      box-shadow: 0 0 0 3px rgba(124,58,237,.1);
    }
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
    .spinner {
      width: 15px; height: 15px; flex-shrink: 0;
      border: 2px solid #c4b5fd; border-top-color: #7c3aed;
      border-radius: 50%;
      animation: spin 0.65s linear infinite;
    }
    @keyframes spin { to { transform: rotate(360deg); } }
  </style>
</head>
<body>
  <div class="card">
    <div class="icon">
      <!-- zap / lightning bolt -->
      <svg viewBox="0 0 24 24"><polyline points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
    </div>
    <h1>Jira Dashboard Connector</h1>
    <p class="sub">
      Paste a Jira board URL below. The connector will fetch your issues and
      write a <code>dashboard.html</code> file to the project root.
    </p>

    <label for="url-input">Jira Board URL</label>
    <input
      id="url-input"
      type="url"
      placeholder="https://yoursite.atlassian.net/jira/software/projects/KEY/boards"
      autocomplete="off"
      spellcheck="false"
    />
    <button id="btn" onclick="generate()">Generate Dashboard</button>

    <div id="status" class="status hidden"></div>
  </div>

  <script>
    async function generate() {
      const url = document.getElementById('url-input').value.trim();
      if (!url) { showStatus('error', 'Please enter a Jira board URL.'); return; }

      const btn = document.getElementById('btn');
      btn.disabled = true;
      showLoading('Fetching issues and building dashboard…');

      try {
        const resp = await fetch('/generate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url }),
        });
        const data = await resp.json();
        if (data.success) {
          showStatus('success', '✓ ' + data.message);
        } else {
          showStatus('error', 'Error: ' + data.error);
        }
      } catch (e) {
        showStatus('error', 'Network error: ' + e.message);
      } finally {
        btn.disabled = false;
      }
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

    document.getElementById('url-input').addEventListener('keydown', function(e) {
      if (e.key === 'Enter') generate();
    });
  </script>
</body>
</html>"""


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


def run_pipeline(board_url):
    """Fetch issues → normalize to UDS → write dashboard.html.

    Returns (output_path, issue_count, project_key).
    """
    project_key, _site = _parse_board_url(board_url)
    jql = f"project = {project_key} ORDER BY updated DESC"

    raw_issues = jira_reader.read_issues(jql, live=True)

    meta = uds.build_meta(
        source_system="jira",
        source_url=board_url,
    )
    project = uds.build_project(
        id=project_key,
        name=project_key,
        key=project_key,
        url=board_url,
    )
    normalized = [uds.build_issue(raw) for raw in raw_issues]
    uds_instance = uds.build_uds(meta, project, normalized)

    output_path = write_html(uds_instance)
    return output_path, len(raw_issues), project_key


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------
class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", ""):
            body = _PAGE_HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path != "/generate":
            self.send_response(404)
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        try:
            data = json.loads(body)
            board_url = data.get("url", "").strip()
            if not board_url:
                raise ValueError("No URL provided.")
            output_path, count, project_key = run_pipeline(board_url)
            noun = "issue" if count == 1 else "issues"
            result = {
                "success": True,
                "message": (
                    f"dashboard.html generated — "
                    f"{count} {noun} from project {project_key}. "
                    f"Open dashboard.html in your browser to view the dashboard."
                ),
                "path": str(output_path),
            }
        except Exception as exc:
            result = {"success": False, "error": str(exc)}

        resp_bytes = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(resp_bytes)))
        self.end_headers()
        self.wfile.write(resp_bytes)

    def log_message(self, fmt, *args):
        pass  # suppress per-request noise; pipeline prints its own progress


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
_PORT = int(os.environ.get("APP_PORT", "8080"))


def main():
    server = http.server.HTTPServer(("127.0.0.1", _PORT), _Handler)
    print(f"Connector UI → http://localhost:{_PORT}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()
