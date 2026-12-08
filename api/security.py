"""API-key authentication: send the key in the X-API-Key header."""

from __future__ import annotations

import hmac

from fastapi import Request, Security
from fastapi.security import APIKeyHeader

from .errors import ApiError

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False,
                              description="One of the keys configured in API_KEYS.")


def require_api_key(request: Request, key: str | None = Security(api_key_header)) -> None:
    settings = request.app.state.settings
    if settings.auth_disabled:
        return
    # Compare against every key in constant time, so timing does not reveal a near match.
    valid = bool(key) and any(hmac.compare_digest(key.encode(), k.encode()) for k in settings.api_keys)
    if not valid:
        raise ApiError(401, "unauthorized", "Missing or invalid API key (X-API-Key header).",
                       headers={"WWW-Authenticate": "ApiKey"})
