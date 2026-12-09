"""Fail-closed external Bearer Token authentication for NODE Gateway."""

from __future__ import annotations

import hmac

from fastapi import HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from config import is_valid_bearer_token_syntax

_GATEWAY_BEARER_SCHEME = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    """Return a sanitized HTTP 401 exception without exposing token details."""
    return HTTPException(
        status_code=401,
        detail={
            "code": "UNAUTHORIZED",
            "message": "Missing or invalid Bearer token",
        },
        headers={"WWW-Authenticate": "Bearer"},
    )


def verify_gateway_bearer_token(
    request: Request,
    _credentials: HTTPAuthorizationCredentials | None = Security(_GATEWAY_BEARER_SCHEME),
) -> None:
    """Validate an exact single Authorization: Bearer <token> header before upstream routing."""
    settings = getattr(request.app.state, "settings", None)
    expected_token = getattr(settings, "gateway_bearer_token", "") if settings is not None else ""
    if not expected_token or not is_valid_bearer_token_syntax(expected_token):
        raise _unauthorized()

    auth_headers = request.headers.getlist("authorization")
    if len(auth_headers) != 1:
        raise _unauthorized()

    raw_header = auth_headers[0]
    parts = raw_header.split(" ")
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        raise _unauthorized()

    presented_token = parts[1]
    if not is_valid_bearer_token_syntax(presented_token):
        raise _unauthorized()

    if not hmac.compare_digest(
        presented_token.encode("ascii"),
        expected_token.encode("ascii"),
    ):
        raise _unauthorized()
