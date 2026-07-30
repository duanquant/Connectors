# main.py — entry point. Runs the full pipeline end to end.
# Uses mock Jira data by default. Set USE_LIVE=true in .env for live MCP reader.
import os
import sys

def _load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())

_load_env()

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "connector", "adapters"))

from connector import uds
from connector.adapters.html_writer import write_html
import jira_reader

def main():
    print("=== Connector Pipeline ===")

    # Step 1: Read
    print("[pipeline] Reading from mock Jira...")
    # raw_issues = jira_reader.read_issues(
    #     "assignee = currentUser() AND status = 'In Progress'"
    # )
    use_live = os.environ.get("USE_LIVE", "false").lower() == "true"
    raw_issues = jira_reader.read_issues(
        "project = BC ORDER BY created DESC",
        live=use_live
    )
    print(f"[pipeline] Retrieved {len(raw_issues)} issues.")

    # Step 2: Normalize to UDS
    print("[pipeline] Normalizing to UDS...")
    meta = uds.build_meta(
        source_system="jira",
        target_system="html_dashboard",
        notes="Generated from mock data."
    )
    project = uds.build_project(
        id="CONN",
        name="Connectors",
        key="CONN"
    )
    uds_issues = [uds.build_issue(raw) for raw in raw_issues]
    uds_instance = uds.build_uds(meta, project, uds_issues)
    print(f"[pipeline] UDS built with {len(uds_issues)} issues.")

    # Step 3: Write to HTML
    print("[pipeline] Writing HTML dashboard...")
    write_html(uds_instance, output_path="dashboard.html")

    print("[pipeline] Done. Open dashboard.html in your browser.")

if __name__ == "__main__":
    main()