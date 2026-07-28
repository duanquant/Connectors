# html_writer.py - Write adapter (owned by Sara Duan)
# Takes a list of flat issue dicts from jira_reader and renders an HTML dashboard.

def write_html(issues, output_path="dashboard.html"):
    """Convert a list of Jira issues into a self-contained HTML dashboard."""
    rows = ""
    for issue in issues:
        rows += f"""
        <tr>
            <td>{issue['key']}</td>
            <td>{issue['summary']}</td>
            <td>{issue['status']}</td>
            <td>{issue['assignee']}</td>
            <td>{issue['priority']}</td>
        </tr>"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Jira Dashboard</title>
    <style>
        body {{ font-family: sans-serif; padding: 40px; background: #f8fafc; }}
        h1 {{ color: #1e293b; }}
        table {{ border-collapse: collapse; width: 100%; background: white; }}
        th {{ background: #7c3aed; color: white; padding: 12px 16px; text-align: left; }}
        td {{ padding: 12px 16px; border-bottom: 1px solid #e2e8f0; }}
        tr:hover {{ background: #f1f5f9; }}
    </style>
</head>
<body>
    <h1>Jira Dashboard</h1>
    <p>{len(issues)} issues found</p>
    <table>
        <thead>
            <tr>
                <th>Key</th>
                <th>Summary</th>
                <th>Status</th>
                <th>Assignee</th>
                <th>Priority</th>
            </tr>
        </thead>
        <tbody>{rows}</tbody>
    </table>
</body>
</html>"""

    with open(output_path, "w") as f:
        f.write(html)

    print(f"[html_writer] Dashboard written to {output_path}")
    return output_path