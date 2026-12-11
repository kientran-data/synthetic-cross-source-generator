"""Multi-token constant-time Bearer Token authentication (AUTH_TOKENS JSON array)."""

from __future__ import annotations

import hmac
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config_loader import is_valid_bearer_token_syntax

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail={"code": "UNAUTHORIZED", "message": "Invalid or missing bearer token"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def verify_bearer_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> None:
    """Validate Authorization: Bearer <token> against configured AUTH_TOKENS list."""
    auth_headers = request.headers.getlist("authorization")
    if len(auth_headers) != 1 or credentials is None:
        raise _unauthorized()
    if credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    presented = credentials.credentials
    if not is_valid_bearer_token_syntax(presented):
        raise _unauthorized()

    settings = getattr(request.app.state, "settings", None)
    tokens: tuple[str, ...] = getattr(settings, "auth_tokens", ()) if settings else ()
    if not tokens:
        raise _unauthorized()

    # Constant-time check across ALL configured tokens (no early break)
    matched = False
    for expected in tokens:
        if hmac.compare_digest(presented, expected):
            matched = True
    if not matched:
        raise _unauthorized()
