# Connector

A guided bridge between enterprise systems. Reads data from a source (e.g. Jira),
normalizes it into a Universal Data Structure (UDS), and writes it to a target
(e.g. an HTML dashboard hosted on SSMH).

## Project Structure
```
314526_Connectors/
├── app.py                         # Web UI — paste a Jira URL, generate dashboard
├── main.py                        # CLI entry point — runs full mock pipeline locally
├── .env.example                   # Copy to .env and fill in your keys
├── scripts/
│   └── get_jira_token.py          # PKCE OAuth flow — fetches Atlassian access token
└── connector/
    ├── orchestrator.py            # Claude reasoning layer — prompt construction
    │                              # and reasoning loop (Sara)
    ├── uds.py                     # Universal Data Structure schema and
    │                              # normalization builders (Hargunn)
    └── adapters/
        ├── jira_reader.py         # Jira read adapter — mock and live REST API
        │                          # modes (Kabir)
        ├── mock_jira.py           # Mock Jira data for local testing (Kabir)
        ├── jira_mcp_reader.py     # Jira MCP adapter — Claude + Context7 (Kabir)
        └── html_writer.py         # HTML write adapter — renders UDS as an
                                   # interactive dashboard (Sara)
```

## Setup

1. Copy `.env.example` to `.env` and fill in your keys
2. `pip install anthropic`
3. Get an Atlassian OAuth token: `python scripts/get_jira_token.py`

## Run

```bash
# Web UI (live Jira data)
python app.py
# → open http://localhost:8080, paste a Jira board URL

# Mock pipeline (no credentials needed)
python main.py
# → opens dashboard.html with mock data
```

## Architecture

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

| Variable | Required | Description |
|---|---|---|
| `ANTHROPIC_API_KEY` | Always | Anthropic API key |
| `JIRA_OAUTH_TOKEN` | Live only | From `scripts/get_jira_token.py` |
| `JIRA_REFRESH_TOKEN` | Live only | For token renewal |
| `JIRA_CLOUD_ID` | Live only | From `scripts/get_jira_token.py --resources` |
| `ATLASSIAN_CLIENT_ID` | Live only | Atlassian OAuth app client ID |
| `ATLASSIAN_CLIENT_SECRET` | Live only | Atlassian OAuth app client secret |
| `JIRA_MCP_URL` | MCP only | Atlassian MCP endpoint |
| `CONTEXT7_MCP_URL` | MCP only | Context7 docs MCP endpoint |
| `USE_LIVE` | Optional | Set to `true` for live Jira data in `main.py` |

## Ownership

| Component | Owner | Status |
|---|---|---|
| Orchestrator, HTML write adapter, UI, live pipeline | Sara | Done |
| Jira read adapter, MCP/Context7 integration | Kabir | In Progress |
| UDS schema | Hargunn | Done |
