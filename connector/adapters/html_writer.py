# html_writer.py - Write adapter (owned by Sara Duan)
# Takes a fully assembled UDS dict (from uds.build_uds()) and renders
# it as a self-contained HTML dashboard, ready to host on SSMH.

# Priority and status badge colors — keyed to UDS normalized values
_STATUS_COLORS = {
    "todo":        ("#e2e8f0", "#475569"),
    "in_progress": ("#dbeafe", "#1d4ed8"),
    "in_review":   ("#fef9c3", "#854d0e"),
    "done":        ("#dcfce7", "#15803d"),
    "blocked":     ("#fee2e2", "#dc2626"),
    "cancelled":   ("#f1f5f9", "#94a3b8"),
}

_PRIORITY_COLORS = {
    "critical": "#dc2626",
    "high":     "#ea580c",
    "medium":   "#d97706",
    "low":      "#16a34a",
    "none":     "#94a3b8",
}

_STATUS_LABELS = {
    "todo":        "To Do",
    "in_progress": "In Progress",
    "in_review":   "In Review",
    "done":        "Done",
    "blocked":     "Blocked",
    "cancelled":   "Cancelled",
}


def _badge(text, bg, color):
    style = (
        f"background:{bg};color:{color};padding:2px 10px;"
        f"border-radius:999px;font-size:0.78rem;font-weight:600;"
    )
    return f'<span style="{style}">{text}</span>'


def _render_issue(issue):
    status_bg, status_color = _STATUS_COLORS.get(
        issue["status"], ("#f1f5f9", "#334155")
    )
    priority_color = _PRIORITY_COLORS.get(issue["priority"], "#94a3b8")
    status_label = _STATUS_LABELS.get(issue["status"], issue["status"])
    assignee = issue["assignee"] or "<em>Unassigned</em>"

    return f"""
    <div style="background:#fff;border:1px solid #e2e8f0;border-radius:10px;
                padding:20px;margin-bottom:16px;box-shadow:0 1px 3px rgba(0,0,0,.06)">
      <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px">
        <span style="font-weight:700;color:#0f172a">{issue["id"]}</span>
        {_badge(status_label, status_bg, status_color)}
        <span style="color:{priority_color};font-size:0.8rem;font-weight:600">
          ▲ {issue["priority"].title()}
        </span>
      </div>
      <div style="font-size:1.05rem;font-weight:600;color:#1e293b;margin-bottom:6px">
        {issue["title"]}
      </div>
      <div style="font-size:0.82rem;color:#94a3b8">
        Assignee: <strong style="color:#475569">{assignee}</strong>
      </div>
    </div>"""


def write_html(uds, output_path="dashboard.html"):
    """
    Convert a UDS dict into a self-contained HTML dashboard.
    Expects the shape produced by uds.build_uds().
    """
    project = uds["project"]
    issues  = uds["issues"]
    meta    = uds["meta"]

    # Summary counts by status
    total       = len(issues)
    todo        = sum(1 for i in issues if i["status"] == "todo")
    in_progress = sum(1 for i in issues if i["status"] == "in_progress")
    done        = sum(1 for i in issues if i["status"] == "done")

    issues_html = "".join(_render_issue(i) for i in issues)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{project["name"]} — Dashboard</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            background: #f8fafc; color: #1e293b; }}
    .header {{ background: #7c3aed; color: white; padding: 28px 40px; }}
    .header h1 {{ font-size: 1.5rem; font-weight: 700; }}
    .header p  {{ opacity: .75; font-size: .9rem; margin-top: 4px; }}
    .stats {{ display: flex; gap: 16px; padding: 24px 40px; flex-wrap: wrap; }}
    .stat {{ background: white; border: 1px solid #e2e8f0; border-radius: 10px;
             padding: 16px 24px; min-width: 120px; text-align: center; }}
    .stat .n {{ font-size: 2rem; font-weight: 700; color: #7c3aed; }}
    .stat .l {{ font-size: .8rem; color: #94a3b8; margin-top: 2px;
                text-transform: uppercase; letter-spacing: .05em; }}
    .issues {{ padding: 0 40px 40px; }}
    .issues h2 {{ font-size: 1rem; font-weight: 600; color: #94a3b8;
                  text-transform: uppercase; letter-spacing: .07em; margin-bottom: 16px; }}
    .footer {{ padding: 20px 40px; font-size: 0.75rem; color: #cbd5e1; }}
  </style>
</head>
<body>
  <div class="header">
    <h1>{project["name"]}</h1>
    <p>Source: {meta["source_system"].title()} 
       &nbsp;·&nbsp; {total} issues
       &nbsp;·&nbsp; Generated: {meta["created_at"][:10]}
    </p>
  </div>
  <div class="stats">
    <div class="stat"><div class="n">{total}</div><div class="l">Total</div></div>
    <div class="stat"><div class="n">{todo}</div><div class="l">To Do</div></div>
    <div class="stat"><div class="n">{in_progress}</div><div class="l">In Progress</div></div>
    <div class="stat"><div class="n">{done}</div><div class="l">Done</div></div>
  </div>
  <div class="issues">
    <h2>Issues</h2>
    {issues_html}
  </div>
  <div class="footer">
    Connector v{meta["uds_version"]} &nbsp;·&nbsp; {meta["extracted_by"]}
  </div>
</body>
</html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"[html_writer] Dashboard written to {output_path}")
    return output_path