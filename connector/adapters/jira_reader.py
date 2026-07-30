# jira_reader.py — Jira read adapter (owned by Kabir Sood).
# Handles auth, the search call, pagination, and parsing.
#
# Design note: _fetch_page is the SEAM — the only function that knows where
# data comes from. Today it reads a mock. To go live, that ONE function
# changes to a real HTTP call; _parse_issue and read_issues stay untouched.

import json
import os
import urllib.error
import urllib.parse
import urllib.request

import mock_jira


# --- live-mode config -------------------------------------------------------
# JIRA_CLOUD_ID: the UUID from scripts/get_jira_token.py --resources
# JIRA_BASE_URL: override the full base if needed; constructed from JIRA_CLOUD_ID otherwise
_JIRA_CLOUD_ID = os.environ.get("JIRA_CLOUD_ID", "")
_JIRA_BASE_URL = (
    os.environ.get("JIRA_BASE_URL")
    or f"https://api.atlassian.com/ex/jira/{_JIRA_CLOUD_ID}/rest/api/3"
)
_JIRA_OAUTH_TOKEN = os.environ.get("JIRA_OAUTH_TOKEN", "")


# --- THE SEAM ---------------------------------------------------------------
# The only function that knows the data source. Its arguments are already
# shaped for the real call (jql, fields, page_token) even though the mock
# ignores jql/fields — so going live doesn't ripple outward.
def _fetch_page(jql, fields, page_token, live=False):
    if not live:
        return mock_jira.MOCK_PAGES[page_token]
    return _fetch_page_live(jql, fields, page_token)
# ----------------------------------------------------------------------------


def _fetch_page_live(jql, fields, page_token):
    if not _JIRA_OAUTH_TOKEN:
        raise RuntimeError(
            "JIRA_OAUTH_TOKEN is not set. Run scripts/get_jira_token.py to obtain one."
        )
    if not _JIRA_CLOUD_ID and not os.environ.get("JIRA_BASE_URL"):
        raise RuntimeError(
            "JIRA_CLOUD_ID is not set. Run scripts/get_jira_token.py --resources to find it."
        )

    params = {
        "jql": jql,
        "fields": ",".join(fields),
    }
    if page_token is not None:
        params["nextPageToken"] = page_token

    url = f"{_JIRA_BASE_URL}/search/jql?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {_JIRA_OAUTH_TOKEN}",
            "Accept": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        raise RuntimeError(f"Jira API error {exc.code}: {body}") from exc


def _parse_issue(raw_issue):
    """Flatten one nested Jira issue into a tidy, flat dict.

    Jira wraps most fields in objects (status -> {"name": ...}), so parsing
    means reaching INTO them. The flat dict we return is the clean handoff
    to the normalization layer.

    Fields use .get() with fallbacks: live Jira commonly returns null for
    unassigned issues; the mock always populates every field.
    """
    fields = raw_issue["fields"]
    return {
        "key": raw_issue["key"],
        "summary": fields.get("summary", ""),
        "status": (fields.get("status") or {}).get("name", ""),
        "assignee": (fields.get("assignee") or {}).get("displayName", "Unassigned"),
        "priority": (fields.get("priority") or {}).get("name", ""),
    }


def read_issues(jql, fields=None, max_pages=10, live=False):
    """Run a JQL query and return all matching issues as flat dicts.

    - Always sends an explicit `fields` list: the search/jql endpoint returns
      only a minimal field set unless you name the fields you want.
    - Pagination is cursor-based via nextPageToken. The loop stops when Jira
      omits the token (last page) OR when max_pages is hit (safety bound
      against the known runaway-pagination bug).
    - live=False (default): reads from mock_jira — no credentials required.
    - live=True: makes real HTTP requests; requires JIRA_OAUTH_TOKEN and
      JIRA_CLOUD_ID (or JIRA_BASE_URL) in the environment.
    """
    if fields is None:
        fields = ["summary", "status", "assignee", "priority"]

    all_issues = []
    page_token = None          # first page is requested with token = None
    pages_fetched = 0

    while True:
        page = _fetch_page(jql, fields, page_token, live=live)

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
