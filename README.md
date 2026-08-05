# Connector

A guided bridge between enterprise systems. Reads data from a source (e.g. Jira),
normalizes it into a Universal Data Structure (UDS), and writes it to a target
(e.g. an HTML dashboard hosted on SSMH).

## Project Structure
```
314526_Connectors/
├── app.py                         # Web UI — connect to Jira, pick a project,
│                                  # generate and view the dashboard
├── auth_helper.py                 # Shared Atlassian OAuth 2.1 (PKCE) logic —
│                                  # used by app.py and get_jira_token.py
├── main.py                        # CLI entry point — runs full mock pipeline locally
├── requirements.txt               # Python dependencies (anthropic)
├── .env.example                   # Copy to .env and fill in your keys
├── scripts/
│   └── get_jira_token.py          # Standalone OAuth flow — prints a token to stdout
└── connector/
    ├── orchestrator.py            # Claude reasoning layer — prompt construction
    │                              # and reasoning loop (Sara)
    ├── uds.py                     # Universal Data Structure schema and
    │                              # normalization builders (Hargunn)
    └── adapters/
        ├── jira_reader.py         # Jira read adapter — mock and live REST API
        │                          # modes (Kabir)
        ├── mock_jira.py           # Mock Jira data for local testing
        ├── jira_mcp_reader.py     # Jira MCP adapter — Claude + Context7 (Kabir, in
        |                          # progress)
        └── html_writer.py         # HTML write adapter — renders UDS as an
                                   # interactive dashboard (Sara)
```

## Setup

One-time developer setup. Nothing here is part of the end-user flow.

1. Register an OAuth 2.0 app at [developer.atlassian.com/console/myapps](https://developer.atlassian.com/console/myapps)
   - Callback URL: `http://localhost:8080/callback`
   - Scopes: `read:jira-work`, `read:jira-user`
2. Copy `.env.example` to `.env` and fill in `ATLASSIAN_CLIENT_ID` and `ATLASSIAN_CLIENT_SECRET`
3. `pip install -r requirements.txt`

## Run

```bash
python app.py
# → open http://localhost:8080
```

From there everything happens in the browser: click **Connect to Jira**, approve
read-only access, pick a project from the dropdown, and click **Generate
dashboard**. **View dashboard** opens the result in a new tab. **Disconnect**
clears the session and returns to the connect screen.

The app writes tokens back to `.env`, so restarting doesn't require
re-authenticating. Expired access tokens refresh automatically. `.env` is
gitignored.

To run the pipeline without any credentials:

```bash
python main.py
# → writes dashboard.html from mock data
```

## Architecture

```
User goal
    ↓
Orchestrator — Claude reasoning layer (prompt + reasoning loop)
    ↓
Jira Read Adapter — live REST API or mock data
    ↓
UDS Normalization — neutral JSON schema, standardized status/priority values
    ↓
HTML Write Adapter — interactive dashboard (filter by assignee, list/board view)
```

Adding a new source = one read adapter\
Adding a new target = one write adapter\
No direct integrations between systems.

## Environment Variables

| Variable | Set by | Description |
|---|---|---|
| `ATLASSIAN_CLIENT_ID` | You | Atlassian OAuth app client ID |
| `ATLASSIAN_CLIENT_SECRET` | You | Atlassian OAuth app client secret |
| `ANTHROPIC_API_KEY` | You | Anthropic API key (orchestrator only) |
| `JIRA_OAUTH_TOKEN` | The app | Access token — written on connect, refreshed on expiry |
| `JIRA_REFRESH_TOKEN` | The app | Used to renew the access token |
| `JIRA_CLOUD_ID` | The app | Atlassian site UUID — resolved on connect |
| `JIRA_MCP_URL` | Default | Atlassian MCP endpoint (`jira_mcp_reader.py` only) |
| `CONTEXT7_MCP_URL` | Default | Context7 docs MCP endpoint |
| `USE_LIVE` | You | Set to `true` for live Jira data in `main.py` |

## Ownership

| Component | Owner | Status |
|---|---|---|
| Orchestrator, HTML write adapter, UI, live pipeline, OAuth | Sara | Done |
| Jira read adapter, MCP/Context7 integration | Kabir | In Progress |
| UDS schema | Hargunn | Done |
