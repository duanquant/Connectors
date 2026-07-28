# jira_reader.py — Jira read adapter (owned by Kabir Sood).
# Handles auth, the search call, pagination, and parsing.
#
# Design note: _fetch_page is the SEAM — the only function that knows where
# data comes from. Today it reads a mock. To go live, that ONE function
# changes to a real HTTP call; _parse_issue and read_issues stay untouched.

import mock_jira


# --- THE SEAM ---------------------------------------------------------------
# The only function that knows the data source. Its arguments are already
# shaped for the real call (jql, fields, page_token) even though the mock
# ignores jql/fields — so going live doesn't ripple outward.
def _fetch_page(jql, fields, page_token):
    page = mock_jira.MOCK_PAGES[page_token]
    return page
# ----------------------------------------------------------------------------


def _parse_issue(raw_issue):
    """Flatten one nested Jira issue into a tidy, flat dict.

    Jira wraps most fields in objects (status -> {"name": ...}), so parsing
    means reaching INTO them. The flat dict we return is the clean handoff
    to the normalization layer.
    """
    fields = raw_issue["fields"]
    return {
        "key": raw_issue["key"],
        "summary": fields["summary"],
        "status": fields["status"]["name"],
        "assignee": fields["assignee"]["displayName"],
        "priority": fields["priority"]["name"],
    }


def read_issues(jql, fields=None, max_pages=10):
    """Run a JQL query and return all matching issues as flat dicts.

    - Always sends an explicit `fields` list: the search/jql endpoint returns
      only a minimal field set unless you name the fields you want.
    - Pagination is cursor-based via nextPageToken. The loop stops when Jira
      omits the token (last page) OR when max_pages is hit (safety bound
      against the known runaway-pagination bug).
    """
    if fields is None:
        fields = ["summary", "status", "assignee", "priority"]

    all_issues = []
    page_token = None          # first page is requested with token = None
    pages_fetched = 0

    while True:
        page = _fetch_page(jql, fields, page_token)

        for raw_issue in page["issues"]:
            all_issues.append(_parse_issue(raw_issue))

        pages_fetched += 1

        # .get() (not []) so a missing key returns None instead of crashing.
        page_token = page.get("nextPageToken")
        if page_token is None:
            break                          # last page — clean stop
        if pages_fetched >= max_pages:
            break                          # safety bound — runaway stop

    return all_issues
