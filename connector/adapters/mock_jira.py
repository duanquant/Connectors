# mock_jira.py — a stand-in for the live Jira API, so we can build without access.
# The shape here mirrors what /rest/api/3/search/jql actually returns:
#   - issues come wrapped in an "issues" list
#   - each field (status, assignee, priority) is a NESTED object, not a plain string
#   - pagination is by nextPageToken; the LAST page simply omits that key
#
# When we go live, this file gets deleted — jira_reader's _fetch_page will hit
# real Jira instead. Nothing else changes.

MOCK_PAGES = {
    # First page is requested with token = None
    None: {
        "issues": [
            {
                "key": "CONN-1",
                "fields": {
                    "summary": "Set up read adapter",
                    "status": {"name": "In Progress"},
                    "assignee": {"displayName": "Kabir Sood"},
                    "priority": {"name": "High"},
                },
            },
            {
                "key": "CONN-2",
                "fields": {
                    "summary": "Define universal schema",
                    "status": {"name": "In Progress"},
                    "assignee": {"displayName": "Kabir Sood"},
                    "priority": {"name": "Medium"},
                },
            },
        ],
        "nextPageToken": "PAGE2",  # more results exist — ask for PAGE2 next
    },
    "PAGE2": {
        "issues": [
            {
                "key": "CONN-3",
                "fields": {
                    "summary": "Wire Context7 docs feed",
                    "status": {"name": "In Progress"},
                    "assignee": {"displayName": "Kabir Sood"},
                    "priority": {"name": "Low"},
                },
            },
        ],
        # No nextPageToken key here — that absence is how Jira signals "last page."
    },
}
