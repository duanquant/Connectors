# Connector

A guided bridge between enterprise systems. Reads data from a source (e.g. Jira),
normalizes it into a Universal Data Structure (UDS), and writes it to a target
(e.g. an HTML dashboard).

## Project Structure
```
314526_Connectors/
├── main.py                        # Entry point — runs the orchestrator
├── .env.example                   # Copy to .env and add your API key
└── connector/
    ├── orchestrator.py            # Claude reasoning layer — prompt construction
    │                              # and reasoning loop (Sara)
    ├── uds.py                     # Universal Data Structure schema and
    │                              # normalization builders (Hargunn)
    └── adapters/
        ├── jira_reader.py         # Jira read adapter — auth, API calls,
        │                          # pagination, response parsing (Kabir)
        ├── mock_jira.py           # Mock Jira data for local testing (Kabir)
        └── html_writer.py         # HTML write adapter — renders UDS as a
                                   # self-contained dashboard (Sara)
```

## Setup & Run

1. Copy `.env.example` to `.env` and fill in your Anthropic API key
2. `pip install anthropic`
3. `python main.py`

## Architecture

User goal → orchestrator → Claude (with Context7 + Jira MCP) → Jira data → UDS → output
