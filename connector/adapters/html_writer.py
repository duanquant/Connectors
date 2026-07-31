# html_writer.py - Write adapter (owned by Sara Duan)
# Takes a fully assembled UDS dict (from uds.build_uds()) and renders
# it as a self-contained HTML dashboard, ready to host on SSMH.

from collections import defaultdict

# Status badge colors — pastel backgrounds, muted text (keyed to UDS normalized values)
_STATUS_COLORS = {
    "todo":        ("#f8fafc", "#64748b"),
    "in_progress": ("#eff6ff", "#3b82f6"),
    "in_review":   ("#fefce8", "#ca8a04"),
    "done":        ("#f0fdf4", "#16a34a"),
    "blocked":     ("#fef2f2", "#ef4444"),
    "cancelled":   ("#f8fafc", "#94a3b8"),
}

# Priority dot colors — 8px circle, no label
_PRIORITY_COLORS = {
    "critical": "#ef4444",
    "high":     "#f97316",
    "medium":   "#eab308",
    "low":      "#22c55e",
    "none":     "#e2e8f0",
}

_STATUS_LABELS = {
    "todo":        "To Do",
    "in_progress": "In Progress",
    "in_review":   "In Review",
    "done":        "Done",
    "blocked":     "Blocked",
    "cancelled":   "Cancelled",
}

# Column order for board view
_STATUS_ORDER = ["todo", "in_progress", "in_review", "done", "blocked", "cancelled"]


# ---------------------------------------------------------------------------
# HTML / JS escaping helpers
# ---------------------------------------------------------------------------

def _html_attr(s):
    """Escape a string for safe use inside an HTML attribute value."""
    return (s.replace("&", "&amp;")
             .replace("<", "&lt;")
             .replace(">", "&gt;")
             .replace('"', "&quot;"))


def _js_str(s):
    """Escape a string for use inside a single-quoted JavaScript string."""
    return s.replace("\\", "\\\\").replace("'", "\\'")


# ---------------------------------------------------------------------------
# List view renderer
# ---------------------------------------------------------------------------

def _render_issue(issue):
    status_bg, status_color = _STATUS_COLORS.get(issue["status"], ("#f8fafc", "#64748b"))
    priority_color = _PRIORITY_COLORS.get(issue["priority"], "#e2e8f0")
    status_label = _STATUS_LABELS.get(
        issue["status"],
        issue["status"].replace("_", " ").title() if issue["status"] else "—",
    )
    assignee      = issue.get("assignee") or "Unassigned"
    assignee_attr = _html_attr(assignee)
    updated       = issue.get("updated_at")
    priority_title = (issue.get("priority") or "none").title()

    meta_parts = [assignee_attr]
    if updated:
        meta_parts.append(f"Updated: {updated[:10]}")
    meta_html = " &nbsp;·&nbsp; ".join(meta_parts)

    return f"""    <div class="issue" data-assignee="{assignee_attr}">
      <div class="issue-left">
        <div class="issue-top">
          <span class="issue-key">{issue["id"] or ""}</span>
          <span class="issue-title">{issue["title"] or ""}</span>
        </div>
        <div class="issue-meta">{meta_html}</div>
      </div>
      <div class="issue-right">
        <span class="dot" style="background:{priority_color}" title="{priority_title} priority"></span>
        <span class="badge" style="background:{status_bg};color:{status_color}">{status_label}</span>
      </div>
    </div>
"""


# ---------------------------------------------------------------------------
# Board view renderers
# ---------------------------------------------------------------------------

def _render_board_card(issue):
    priority_color = _PRIORITY_COLORS.get(issue.get("priority"), "#e2e8f0")
    priority_title = (issue.get("priority") or "none").title()
    assignee       = issue.get("assignee") or "Unassigned"
    assignee_attr  = _html_attr(assignee)
    return (
        '<div class="board-card" data-assignee="' + assignee_attr + '">'
        '<div class="board-card-top">'
        '<span class="issue-key">' + (issue.get("id") or "") + '</span>'
        '<span class="dot" style="background:' + priority_color + '" title="' + priority_title + ' priority"></span>'
        '</div>'
        '<div class="board-card-title">' + (issue.get("title") or "") + '</div>'
        '<div class="board-card-meta">' + assignee_attr + '</div>'
        '</div>\n'
    )


def _render_board_columns(issues):
    grouped = defaultdict(list)
    for issue in issues:
        grouped[issue["status"]].append(issue)

    html = ""
    for status in _STATUS_ORDER:
        col_issues = grouped.get(status)
        if not col_issues:
            continue
        status_bg, status_color = _STATUS_COLORS.get(status, ("#f8fafc", "#64748b"))
        label = _STATUS_LABELS.get(status, status.replace("_", " ").title())
        cards = "".join(_render_board_card(i) for i in col_issues)
        html += (
            '<div class="board-col">'
            '<div class="board-col-header">'
            '<span class="badge" style="background:' + status_bg + ';color:' + status_color + '">' + label + '</span>'
            '<span class="board-col-count">' + str(len(col_issues)) + '</span>'
            '</div>'
            '<div class="board-col-body">' + cards + '</div>'
            '</div>\n'
        )
    return html


# ---------------------------------------------------------------------------
# Main writer
# ---------------------------------------------------------------------------

def write_html(uds, output_path="dashboard.html"):
    """
    Convert a UDS dict into a self-contained HTML dashboard.
    Expects the shape produced by uds.build_uds().
    """
    project = uds["project"]
    issues  = uds["issues"]
    meta    = uds["meta"]

    total       = len(issues)
    todo        = sum(1 for i in issues if i["status"] == "todo")
    in_progress = sum(1 for i in issues if i["status"] == "in_progress")
    done        = sum(1 for i in issues if i["status"] == "done")
    pct_done    = round(done / total * 100) if total else 0

    issues_html = "".join(_render_issue(i) for i in issues)
    board_html  = _render_board_columns(issues)
    project_key = project.get("key") or project.get("name") or ""
    source      = meta.get("source_system", "").title()
    generated   = meta.get("created_at", "")[:10]

    # Build assignee filter pills — computed before the f-string to avoid brace conflicts
    assignees = sorted({(i.get("assignee") or "Unassigned") for i in issues})
    pill_parts = [
        "<button class=\"filter-pill active\" data-filter=\"all\" onclick=\"setFilter('all')\">All</button>"
    ]
    for a in assignees:
        a_attr    = _html_attr(a)
        a_onclick = _html_attr(_js_str(a))   # JS-escaped then HTML-escaped for the onclick attr
        pill_parts.append(
            "<button class=\"filter-pill\" data-filter=\"" + a_attr + "\""
            " onclick=\"setFilter('" + a_onclick + "')\">" + a_attr + "</button>"
        )
    pills_html = "\n    ".join(pill_parts)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{project["name"]} — Dashboard</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto,
                   'Helvetica Neue', Arial, sans-serif;
      background: #f8fafc;
      color: #0f172a;
      -webkit-font-smoothing: antialiased;
      min-height: 100vh;
    }}

    /* ── Header ──────────────────────────────────────── */
    .header {{ background: #fff; border-bottom: 1px solid #f1f5f9; }}
    .header-inner {{ padding: 36px 48px 24px; }}
    .project-pill {{
      display: inline-block;
      font-family: ui-monospace, 'SF Mono', 'Cascadia Code', 'Courier New', monospace;
      font-size: 0.68rem;
      font-weight: 700;
      letter-spacing: 0.07em;
      text-transform: uppercase;
      color: #7c3aed;
      background: #f5f3ff;
      padding: 3px 8px;
      border-radius: 5px;
      margin-bottom: 12px;
    }}
    .header h1 {{
      font-size: 1.7rem;
      font-weight: 800;
      color: #0f172a;
      letter-spacing: -0.025em;
      line-height: 1.15;
      margin-bottom: 8px;
    }}
    .header-meta {{ font-size: 0.8rem; color: #94a3b8; }}
    .progress-track {{ height: 3px; background: #f1f5f9; }}
    .progress-fill  {{ height: 3px; background: #7c3aed; }}

    /* ── Stats ───────────────────────────────────────── */
    .stats {{
      display: flex;
      align-items: stretch;
      background: #fff;
      border-bottom: 1px solid #f1f5f9;
      padding: 0 48px;
    }}
    .stat {{
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 3px;
      padding: 18px 32px 18px 0;
      margin-right: 32px;
    }}
    .stat + .stat {{ padding-left: 32px; margin-left: 0; border-left: 1px solid #f1f5f9; }}
    .stat:first-child {{ padding-left: 0; }}
    .stat-n {{
      font-size: 1.25rem;
      font-weight: 700;
      color: #0f172a;
      letter-spacing: -0.02em;
      line-height: 1;
    }}
    .stat-l {{
      font-size: 0.68rem;
      font-weight: 600;
      color: #94a3b8;
      text-transform: uppercase;
      letter-spacing: 0.07em;
    }}

    /* ── Filter bar ──────────────────────────────────── */
    .filter-bar {{
      display: flex;
      align-items: center;
      gap: 6px;
      background: #fff;
      border-bottom: 1px solid #f1f5f9;
      padding: 12px 48px;
      flex-wrap: wrap;
    }}
    .filter-pill {{
      font-size: 0.72rem;
      font-weight: 600;
      color: #64748b;
      background: #fff;
      border: 1px solid #e2e8f0;
      border-radius: 999px;
      padding: 4px 12px;
      cursor: pointer;
      transition: color 0.12s, background 0.12s, border-color 0.12s;
      letter-spacing: 0.01em;
    }}
    .filter-pill:hover {{ border-color: #7c3aed; color: #7c3aed; }}
    .filter-pill.active {{ background: #7c3aed; color: #fff; border-color: #7c3aed; }}

    /* ── Issues section ──────────────────────────────── */
    .issues-section {{ padding: 28px 48px 56px; }}
    .issues-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 14px;
    }}
    .issues-heading {{
      font-size: 0.68rem;
      font-weight: 700;
      color: #94a3b8;
      text-transform: uppercase;
      letter-spacing: 0.08em;
    }}
    .view-toggle {{
      display: flex;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      overflow: hidden;
    }}
    .view-btn {{
      font-size: 0.72rem;
      font-weight: 600;
      color: #64748b;
      background: #fff;
      border: none;
      padding: 5px 14px;
      cursor: pointer;
      transition: background 0.12s, color 0.12s;
    }}
    .view-btn + .view-btn {{ border-left: 1px solid #e2e8f0; }}
    .view-btn.active {{ background: #7c3aed; color: #fff; }}

    /* ── List view cards ─────────────────────────────── */
    .issue {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      background: #fff;
      border: 1px solid #f1f5f9;
      border-radius: 10px;
      padding: 13px 18px;
      margin-bottom: 6px;
      transition: border-color 0.12s, box-shadow 0.12s;
      cursor: default;
    }}
    .issue:hover {{ border-color: #e2e8f0; box-shadow: 0 2px 8px rgba(0,0,0,.04); }}
    .issue-left {{
      flex: 1;
      min-width: 0;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}
    .issue-top {{ display: flex; align-items: baseline; gap: 12px; }}
    .issue-key {{
      font-family: ui-monospace, 'SF Mono', 'Cascadia Code', 'Courier New', monospace;
      font-size: 0.7rem;
      font-weight: 600;
      color: #94a3b8;
      flex-shrink: 0;
      letter-spacing: 0.02em;
    }}
    .issue-title {{
      font-size: 0.9rem;
      font-weight: 600;
      color: #0f172a;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .issue-meta {{ font-size: 0.72rem; color: #94a3b8; }}
    .issue-right {{ display: flex; align-items: center; gap: 8px; flex-shrink: 0; }}

    /* ── Shared: dot + badge ─────────────────────────── */
    .dot {{ width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }}
    .badge {{
      font-size: 0.68rem;
      font-weight: 600;
      padding: 3px 9px;
      border-radius: 999px;
      white-space: nowrap;
      letter-spacing: 0.01em;
    }}

    /* ── Board view ──────────────────────────────────── */
    .board-columns {{
      display: flex;
      gap: 12px;
      overflow-x: auto;
      padding-bottom: 16px;
    }}
    .board-col {{
      flex: 1;
      min-width: 220px;
      display: flex;
      flex-direction: column;
    }}
    .board-col-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 10px;
    }}
    .board-col-count {{ font-size: 0.7rem; font-weight: 600; color: #94a3b8; }}
    .board-col-body {{ display: flex; flex-direction: column; gap: 6px; }}
    .board-card {{
      background: #fff;
      border: 1px solid #f1f5f9;
      border-radius: 8px;
      padding: 12px 14px;
      transition: border-color 0.12s, box-shadow 0.12s;
      cursor: default;
    }}
    .board-card:hover {{ border-color: #e2e8f0; box-shadow: 0 2px 6px rgba(0,0,0,.04); }}
    .board-card-top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 6px;
    }}
    .board-card-title {{
      font-size: 0.82rem;
      font-weight: 600;
      color: #0f172a;
      line-height: 1.35;
      margin-bottom: 6px;
    }}
    .board-card-meta {{ font-size: 0.7rem; color: #94a3b8; }}

    /* ── Footer ──────────────────────────────────────── */
    .footer {{
      text-align: center;
      padding: 0 48px 28px;
      font-size: 0.68rem;
      color: #cbd5e1;
      letter-spacing: 0.03em;
    }}
  </style>
</head>
<body>

  <div class="header">
    <div class="header-inner">
      <div class="project-pill">{project_key}</div>
      <h1>{project["name"]}</h1>
      <div class="header-meta">
        {source} &nbsp;·&nbsp; {total} issues &nbsp;·&nbsp; Generated {generated}
      </div>
    </div>
    <div class="progress-track">
      <div class="progress-fill" style="width:{pct_done}%"></div>
    </div>
  </div>

  <div class="stats">
    <div class="stat"><div class="stat-n">{total}</div><div class="stat-l">Total</div></div>
    <div class="stat"><div class="stat-n">{todo}</div><div class="stat-l">To Do</div></div>
    <div class="stat"><div class="stat-n">{in_progress}</div><div class="stat-l">In Progress</div></div>
    <div class="stat"><div class="stat-n">{done}</div><div class="stat-l">Done</div></div>
  </div>

  <div class="filter-bar">
    {pills_html}
  </div>

  <div class="issues-section">
    <div class="issues-header">
      <span class="issues-heading" id="issue-count">{total} Issues</span>
      <div class="view-toggle">
        <button class="view-btn active" id="btn-list" onclick="setView('list')">List</button>
        <button class="view-btn" id="btn-board" onclick="setView('board')">Board</button>
      </div>
    </div>

    <div id="list-view">
{issues_html}    </div>

    <div id="board-view" style="display:none">
      <div class="board-columns">
{board_html}      </div>
    </div>
  </div>

  <div class="footer">
    Connector {meta["uds_version"]} &nbsp;·&nbsp; {meta["extracted_by"]}
  </div>

  <script>
    (function() {{
      var currentFilter = 'all';

      function setFilter(assignee) {{
        currentFilter = assignee;
        document.querySelectorAll('.filter-pill').forEach(function(p) {{
          p.classList.toggle('active', p.dataset.filter === assignee);
        }});
        applyFilter();
      }}

      function setView(view) {{
        document.getElementById('btn-list').classList.toggle('active', view === 'list');
        document.getElementById('btn-board').classList.toggle('active', view === 'board');
        document.getElementById('list-view').style.display = view === 'list' ? '' : 'none';
        document.getElementById('board-view').style.display = view === 'board' ? '' : 'none';
        applyFilter();
      }}

      function applyFilter() {{
        var f = currentFilter;

        document.querySelectorAll('#list-view .issue').forEach(function(el) {{
          el.style.display = (f === 'all' || el.dataset.assignee === f) ? '' : 'none';
        }});

        document.querySelectorAll('#board-view .board-card').forEach(function(el) {{
          el.style.display = (f === 'all' || el.dataset.assignee === f) ? '' : 'none';
        }});

        document.querySelectorAll('.board-col').forEach(function(col) {{
          var count = 0;
          col.querySelectorAll('.board-card').forEach(function(c) {{
            if (c.style.display !== 'none') count++;
          }});
          col.querySelector('.board-col-count').textContent = count;
        }});

        var visible = 0;
        document.querySelectorAll('#list-view .issue').forEach(function(el) {{
          if (el.style.display !== 'none') visible++;
        }});
        document.getElementById('issue-count').textContent =
          visible + (visible === 1 ? ' Issue' : ' Issues');
      }}

      window.setFilter = setFilter;
      window.setView   = setView;
    }})();
  </script>

</body>
</html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"[html_writer] Dashboard written to {output_path}")
    return output_path
