# UDS schema — owned by Hargunn Sandhu. See README for architecture overview.
# uds.py — Universal Data Structure schema
#
# This module owns the shape of every UDS instance produced by this system.
# Read adapters (jira_reader, future ServiceNow reader, etc.) hand their raw
# parsed dicts to the builders here; the normalized UDS dicts they get back
# are what write adapters and the orchestrator consume.
#
# Nothing in here knows about Jira specifically — that's intentional.
# The normalization maps translate source-system strings into UDS-standard
# values so the rest of the system always sees "in_progress", never
# "In Progress" or "IN PROGRESS" or "InProgress".

from datetime import datetime, timezone

UDS_VERSION = "1.0"


# --- Normalization maps ------------------------------------------------------
# Keys are lowercased before lookup, so casing in source data never matters.
# Add new entries here when a new source system uses different terminology —
# the builders below don't need to change.

_STATUS_MAP = {
    "to do":       "todo",
    "open":        "todo",
    "backlog":     "todo",
    "in progress": "in_progress",
    "in review":   "in_review",
    "done":        "done",
    "closed":      "done",
    "resolved":    "done",
    "blocked":     "blocked",
    "cancelled":   "cancelled",
    "canceled":    "cancelled",
}

_PRIORITY_MAP = {
    "blocker":  "critical",
    "critical": "critical",
    "highest":  "critical",
    "high":     "high",
    "medium":   "medium",
    "low":      "low",
    "lowest":   "low",
    "trivial":  "none",
    "none":     "none",
}

_TYPE_MAP = {
    "bug":      "bug",
    "task":     "task",
    "story":    "story",
    "epic":     "epic",
    "sub-task": "subtask",
    "subtask":  "subtask",
}


def _normalize(value, mapping, fallback):
    """Look up a raw string in a normalization map, case-insensitively.
    Returns fallback if the value is None or not found in the map."""
    if not value:
        return fallback
    return mapping.get(value.lower().strip(), fallback)


# --- Builders ----------------------------------------------------------------
# Each builder takes raw data and returns a UDS-shaped dict.
# Always use these instead of constructing dicts by hand — they guarantee
# the shape matches the spec in UDS_SPEC.md.

def build_meta(source_system, source_url=None, target_system="html_dashboard",
               source_system_version=None, notes=None):
    """Build the meta block — provenance record for this UDS instance."""
    return {
        "uds_version":           UDS_VERSION,
        "created_at":            datetime.now(timezone.utc).isoformat(),
        "source_system":         source_system,
        "source_system_version": source_system_version,
        "source_url":            source_url,
        "target_system":         target_system,
        "extracted_by":          "connector-v0.1",
        "notes":                 notes,
    }


def build_project(id, name, key=None, description=None, lead=None,
                  created_at=None, updated_at=None, status="active",
                  url=None, custom_fields=None):
    """Build the project block — the top-level container from the source system.

    In Jira this is a Project; in ADO a Team Project; in Monday a Board.
    """
    return {
        "id":            id,
        "name":          name,
        "key":           key,
        "description":   description,
        "lead":          lead,
        "created_at":    created_at,
        "updated_at":    updated_at,
        "status":        status,
        "url":           url,
        "custom_fields": custom_fields or {},
    }


def build_issue(raw):
    """Normalize one parsed issue dict into a UDS issue.

    Expects the flat dict shape that jira_reader._parse_issue returns:
      { key, summary, status, assignee, priority }
    Any extra keys (description, labels, sprint, etc.) are passed through
    if present, so the builder works whether the reader returns a minimal
    dict or a fully populated one.
    """
    return {
        "id":            raw.get("key"),
        "title":         raw.get("summary"),
        "type":          _normalize(raw.get("type"),     _TYPE_MAP,     "other"),
        "status":        _normalize(raw.get("status"),   _STATUS_MAP,   "todo"),
        "priority":      _normalize(raw.get("priority"), _PRIORITY_MAP, "none"),
        "description":   raw.get("description"),
        "assignee":      raw.get("assignee"),
        "reporter":      raw.get("reporter"),
        "created_at":    raw.get("created_at"),
        "updated_at":    raw.get("updated_at"),
        "due_date":      raw.get("due_date"),
        "resolved_at":   raw.get("resolved_at"),
        "url":           raw.get("url"),
        "parent_id":     raw.get("parent_id"),
        "labels":        raw.get("labels") or [],
        "sprint":        raw.get("sprint"),
        "story_points":  raw.get("story_points"),
        "comments":      raw.get("comments") or [],
        "attachments":   raw.get("attachments") or [],
        "custom_fields": raw.get("custom_fields") or {},
    }


def build_user(id, display_name, email=None, username=None,
               avatar_url=None, source_id=None, active=True):
    """Build a user entry.

    Users are stored once in the top-level users array and referenced by id
    from issues, comments, and attachments — not embedded inline.
    """
    return {
        "id":           id,
        "display_name": display_name,
        "email":        email,
        "username":     username,
        "avatar_url":   avatar_url,
        "source_id":    source_id,
        "active":       active,
    }


def build_uds(meta, project, issues, users=None):
    """Assemble a complete UDS instance from its four parts.

    This is the final hand-off object. Write adapters receive this dict
    and convert it into whatever the target system needs.
    """
    return {
        "meta":    meta,
        "project": project,
        "issues":  issues,
        "users":   users or [],
    }