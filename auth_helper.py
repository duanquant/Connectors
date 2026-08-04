"""
auth_helper.py — Shared Atlassian OAuth 2.1 (Authorization Code + PKCE) logic.

This module owns the crypto and HTTP pieces of the OAuth flow so they live in
exactly one place. Both app.py (in-app flow, callback on :8080) and
scripts/get_jira_token.py (standalone CLI, callback on :8000) import from here.

Nothing in this module runs a callback server or opens a browser — the callers
own that, because they differ (a route on the app's server vs. a throwaway
one-shot server in the script). Everything here is pure request/response.
"""

import base64
import hashlib
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request

# ---------------------------------------------------------------------------
# Endpoints and scopes (shared by every caller)
# ---------------------------------------------------------------------------
AUTH_URL = "https://auth.atlassian.com/authorize"
TOKEN_URL = "https://auth.atlassian.com/oauth/token"
ACCESSIBLE_RESOURCES_URL = "https://api.atlassian.com/oauth/token/accessible-resources"
SCOPES = "read:jira-work read:jira-user offline_access"


# ---------------------------------------------------------------------------
# PKCE
# ---------------------------------------------------------------------------
def pkce_pair():
    """Return a (verifier, challenge) PKCE pair (S256)."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


def new_state():
    """Return a random state token for CSRF protection."""
    return secrets.token_urlsafe(16)


# ---------------------------------------------------------------------------
# Authorize URL
# ---------------------------------------------------------------------------
def build_authorize_url(client_id, redirect_uri, state, challenge, scopes=SCOPES):
    """Build the Atlassian consent URL the user's browser is sent to."""
    params = {
        "audience": "api.atlassian.com",
        "client_id": client_id,
        "scope": scopes,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


# ---------------------------------------------------------------------------
# Token exchange / refresh
# ---------------------------------------------------------------------------
def _post_token(payload):
    """POST a JSON payload to the token endpoint and return the parsed response."""
    req = urllib.request.Request(
        TOKEN_URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


def exchange_code(code, verifier, client_id, client_secret, redirect_uri):
    """Exchange an authorization code for tokens. Returns the raw token dict."""
    return _post_token({
        "grant_type": "authorization_code",
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
    })


def refresh_access_token(refresh_token, client_id, client_secret):
    """Exchange a refresh token for a new access token. Returns the raw token dict.

    Atlassian rotates refresh tokens, so the response usually contains a NEW
    refresh_token — callers should persist whatever comes back.
    """
    return _post_token({
        "grant_type": "refresh_token",
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
    })


# ---------------------------------------------------------------------------
# Accessible resources (cloudId lookup)
# ---------------------------------------------------------------------------
def get_accessible_resources(access_token):
    """Return the list of Atlassian sites this token can reach.

    Each entry has 'id' (the cloudId UUID), 'name', 'url', and 'scopes'.
    """
    req = urllib.request.Request(
        ACCESSIBLE_RESOURCES_URL,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        },
        method="GET",
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())
