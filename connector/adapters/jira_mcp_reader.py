# jira_mcp_reader.py — Jira read adapter, MCP-CONNECTOR variant (owned by Kabir Sood).
#
# This is the "Claude calls Jira" path from the architecture diagram: one Claude
# API call with two MCP servers attached — Jira (live source) and Context7 (docs) —
# where Claude reasons + acts (JQL query -> scan results -> decide next) until done.
#
# It is a drop-in sibling of jira_reader.py: read_issues() returns the SAME flat-dict
# shape (key/summary/status/assignee/priority), so downstream normalization into the
# UDS doesn't care which reader produced the data. Pick the path; the handoff is identical.
#
# STATUS: full architecture, no live connection required to inspect it. Run with
# dry_run=True to assemble and print the exact connector request WITHOUT sending —
# that's how we verify the wiring today, before Rovo/OAuth and the board are sorted.

import json
import os

import anthropic


# --- connector constants ----------------------------------------------------
# The MCP connector beta is versioned; this is the current one (Nov 2025 revision).
# If a call 400s about an unknown beta, re-check the docs — it changes.
MCP_BETA = "mcp-client-2025-11-20"

# Model: default matches the orchestrator scaffold already in the repo so we don't
# silently switch models. Override with ANTHROPIC_MODEL. Confirm the string in Console.
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")

# Jira (Atlassian Rovo remote MCP). Cloud-only. authv2 endpoint (/v1/sse dies 2026-06-30).
JIRA_MCP_URL = os.environ.get("JIRA_MCP_URL", "https://mcp.atlassian.com/v1/mcp/authv2")
# OAuth 2.1 token you fetch by hand (README). Empty is fine for dry_run.
JIRA_OAUTH_TOKEN = os.environ.get("JIRA_OAUTH_TOKEN", "")

# Context7 (up-to-date Jira REST/JQL docs). Attached anonymously: the connector can't
# send Context7's custom CONTEXT7_API_KEY header, so we ride the free tier for now.
CONTEXT7_MCP_URL = os.environ.get("CONTEXT7_MCP_URL", "https://mcp.context7.com/mcp")

# Loop guardrails.
MAX_STEPS = int(os.environ.get("READ_ADAPTER_MAX_STEPS", "8"))
MAX_TOKENS = int(os.environ.get("READ_ADAPTER_MAX_TOKENS", "4096"))

# Read-only safety net: hard-disable known Jira write tools (belt-and-suspenders with
# the read-only system prompt). Names vary by release — run discover_tools() to confirm.
JIRA_WRITE_TOOLS_DENYLIST = [
    "createJiraIssue",
    "editJiraIssue",
    "transitionJiraIssue",
    "addCommentToJiraIssue",
    "deleteJiraIssue",
]

SYSTEM_PROMPT = """\
You are the READ ADAPTER of a data connector. Read work-tracking data out of a live
Jira instance and return it as JSON. Use the Jira tools to search/read issues (prefer
JQL). Use the Context7 tools ONLY when unsure of exact Jira REST/JQL syntax.

Hard rules:
- READ ONLY. Never create, edit, transition, delete, or comment on any issue.
- Make as few tool calls as needed; batch with JQL rather than one issue at a time.
- When you have what the task needs, STOP calling tools and answer.

Final answer: return ONLY a JSON array (no prose, no markdown fences), each element:
{"key": "PROJ-1", "summary": "", "status": "", "assignee": "", "priority": ""}
Use "" for anything missing (assignee -> "Unassigned"). Do not invent values.
"""


# --- request assembly (the architecture; no network) ------------------------
def _mcp_servers():
    servers = [
        {"type": "url", "url": JIRA_MCP_URL, "name": "jira",
         "authorization_token": JIRA_OAUTH_TOKEN},
        # Context7 anonymous (no authorization_token) — free-tier docs lookups.
        {"type": "url", "url": CONTEXT7_MCP_URL, "name": "context7"},
    ]
    return servers


def _toolsets():
    # Every server in mcp_servers MUST be referenced by exactly one mcp_toolset,
    # or the request fails validation.
    return [
        {"type": "mcp_toolset", "mcp_server_name": "jira",
         "configs": {name: {"enabled": False} for name in JIRA_WRITE_TOOLS_DENYLIST}},
        {"type": "mcp_toolset", "mcp_server_name": "context7"},
    ]


def build_request(goal, messages=None):
    """Assemble the exact kwargs for client.beta.messages.create — no call made.

    This IS the Context7/MCP wiring. Print it (dry_run) to verify the shape without
    credentials or a live board.
    """
    if messages is None:
        messages = [{"role": "user", "content":
                     f"Task: {goal}\n\nRead the necessary Jira data and return the JSON array described."}]
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM_PROMPT,
        "messages": messages,
        "mcp_servers": _mcp_servers(),
        "tools": _toolsets(),
        "betas": [MCP_BETA],
    }


# --- parsing (offline-testable) ---------------------------------------------
def _final_text(content):
    return "".join(getattr(b, "type", "") == "text" and getattr(b, "text", "") or ""
                   for b in content).strip()


def _parse_final(raw_text):
    """Claude's JSON array -> the same flat dicts jira_reader produces."""
    text = raw_text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("["): text.rfind("]") + 1]
    data = json.loads(text)
    issues = []
    for item in data:
        issues.append({
            "key": item.get("key", ""),
            "summary": item.get("summary", ""),
            "status": item.get("status", ""),
            "assignee": item.get("assignee", "Unassigned") or "Unassigned",
            "priority": item.get("priority", ""),
        })
    return issues


# --- the loop (live) --------------------------------------------------------
def read_issues(goal, dry_run=False, max_steps=MAX_STEPS):
    """Read Jira for a plain-language goal via the MCP connector.

    dry_run=True  -> assemble + return the request only (no network, no creds needed).
    dry_run=False -> run the connector loop and return flat issue dicts.
    """
    request = build_request(goal)

    if dry_run:
        return request

    if not JIRA_OAUTH_TOKEN:
        raise RuntimeError(
            "JIRA_OAUTH_TOKEN is empty. Fetch an OAuth token (see README) or call with "
            "dry_run=True to inspect the wiring without connecting."
        )

    client = anthropic.Anthropic()   # reads ANTHROPIC_API_KEY from env
    messages = request["messages"]

    for step in range(1, max_steps + 1):
        print(f"[step {step}/{max_steps}] calling Claude ...")
        resp = client.beta.messages.create(**{**request, "messages": messages})
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason == "pause_turn":
            continue                 # long turn paused; resend to continue
        return _parse_final(_final_text(resp.content))

    raise RuntimeError(f"Hit max_steps ({max_steps}) without a final answer.")


def discover_tools():
    """One-shot probe: print the tool names each server actually exposes, so you can
    set JIRA_WRITE_TOOLS_DENYLIST to the real names. Needs a live token."""
    client = anthropic.Anthropic()
    req = build_request("List every tool you have available, grouped by server.")
    resp = client.beta.messages.create(**req)
    print(_final_text(resp.content))
