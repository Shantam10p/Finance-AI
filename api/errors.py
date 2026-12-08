"""Errors as RFC 9457 problem details (application/problem+json).

Every error body has: type, title, status, detail, code (stable, for clients to branch on),
instance (the request path) and request_id (also sent as the X-Request-ID header).
Unexpected errors are logged with their traceback and answered with a generic message,
so no internal path or customer figure leaves the server.
"""

from __future__ import annotations

import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("api")
PROBLEM_JSON = "application/problem+json"


class ApiError(Exception):
    def __init__(self, status: int, code: str, detail: str, *, headers: dict | None = None, **extra) -> None:
        super().__init__(detail)
        self.status, self.code, self.detail, self.headers, self.extra = status, code, detail, headers, extra


def not_found(kind: str, ident: str) -> ApiError:
    return ApiError(404, f"{kind}_not_found", f"No {kind.replace('_', ' ')} with id {ident!r}.")


def problem(request: Request, status: int, code: str, detail: str, headers: dict | None = None, **extra) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    body = {
        "type": f"https://finance-ai/problems/{code.replace('_', '-')}",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
        "code": code,
        "instance": request.url.path,
        "request_id": request_id,
        **extra,
    }
    headers = dict(headers or {})
    if request_id:
        headers["X-Request-ID"] = request_id
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        return problem(request, exc.status, exc.code, exc.detail, exc.headers, **exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        errors = [{"location": list(e.get("loc", ())), "message": e.get("msg"), "type": e.get("type")}
                  for e in exc.errors()]
        return problem(request, 422, "invalid_request", "The request is not valid; see errors.", errors=errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        detail = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
        return problem(request, exc.status_code, code, detail, getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        logger.exception("Unhandled error (request %s)", getattr(request.state, "request_id", "-"))
        return problem(request, 500, "internal_error", "An unexpected error occurred. Quote the request_id.")
