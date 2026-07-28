# main_demo.py — run the reader and print results. This is the TP demo.
# Run it with:  python main_demo.py

import jira_reader

if __name__ == "__main__":
    # Real JQL. The mock ignores it, but writing real JQL now means we're
    # already learning the query language we'll need when live.
    query = "assignee = currentUser() AND status = 'In Progress'"

    issues = jira_reader.read_issues(query)

    print(f"Found {len(issues)} issues:\n")
    for issue in issues:
        print(f"  {issue['key']}: {issue['summary']}")
        print(f"     status={issue['status']}, "
              f"assignee={issue['assignee']}, "
              f"priority={issue['priority']}\n")
