"""FastAPI application factory.

    uvicorn api.main:create_app --factory          (or: python run_api.py)

Client flow:
    POST /v1/ingestions            upload the PDFs (multipart, several files)  -> documents
    POST /v1/extractions           {"ingestion_id": ...}                       -> 202 + job
    GET  /v1/extractions/{id}      poll until status is succeeded / failed
    GET  /v1/extractions/{id}/spreadsheet                                      -> the filled .xlsx
"""

from __future__ import annotations

import logging
import re
import uuid
from contextlib import asynccontextmanager
from typing import Callable

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from extraction import ExtractionConfig, GeminiSettings

from . import __version__, errors
from .errors import problem
from .routers import documents, extractions, health, ingestions
from .security import require_api_key
from .services import ExtractionJobs
from .settings import PROJECT_ROOT, ApiSettings
from .store import Store

logger = logging.getLogger("api")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_MULTIPART_OVERHEAD = 1024 * 1024
FRONTEND_DIR = PROJECT_ROOT / "frontend"
# The page loads only its own files and talks only to this server.
_UI_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
           "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

DESCRIPTION = """
Turns a customer's financial statements (PDF) into the bank's credit-spreading spreadsheet.

1. **Ingest**: `POST /v1/ingestions` with one or more PDFs (e.g. audited and provisional statements).
2. **Extract**: `POST /v1/extractions` with the `ingestion_id`. The job reads every page, combines the
   documents into one case (one column per fiscal year, the best source per year) and fills the template.
3. **Poll**: `GET /v1/extractions/{id}` until `status` is `succeeded` or `failed`.
4. **Download**: `GET /v1/extractions/{id}/spreadsheet`; checks and open points at `/report`.

Authenticate with the `X-API-Key` header. Errors are `application/problem+json` with a stable `code`.
"""


def create_app(settings: ApiSettings | None = None, *,
               gemini_settings: Callable[[], GeminiSettings] = GeminiSettings.from_env,
               gemini_client: Callable[[], object] | None = None,
               extraction_config: ExtractionConfig | None = None) -> FastAPI:
    settings = settings or ApiSettings.from_env()
    if not settings.api_keys and not settings.auth_disabled:
        raise RuntimeError("No API keys configured: set API_KEYS (comma-separated), "
                           "or API_AUTH_DISABLED=true for local development only.")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = Store(settings.data_dir)
        jobs = ExtractionJobs(store, settings, gemini_settings, gemini_client, extraction_config)
        interrupted = jobs.recover()
        if interrupted:
            logger.warning("%d extraction jobs were interrupted by a restart and marked failed", interrupted)
        if settings.auth_disabled:
            logger.warning("API authentication is DISABLED (API_AUTH_DISABLED=true): local development only")
        app.state.store, app.state.jobs = store, jobs
        yield
        jobs.shutdown()

    app = FastAPI(
        title="Finance AI: credit spreading API", version=__version__, description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )
    app.state.settings = settings
    errors.install(app)

    max_body = settings.max_upload_bytes * settings.max_files + _MULTIPART_OVERHEAD

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get("X-Request-ID", "")
        request.state.request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > max_body:
            return problem(request, 413, "request_too_large", "The request body is larger than the upload limit.")
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/v1/"):
            response.headers["Cache-Control"] = "no-store"          # customer data: never cached
        elif request.url.path.startswith("/ui"):
            response.headers["Content-Security-Policy"] = _UI_CSP
            response.headers["X-Frame-Options"] = "DENY"
        return response

    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                           allow_methods=["GET", "POST", "DELETE"], allow_headers=["X-API-Key", "Content-Type",
                                                                                   "X-Request-ID"],
                           expose_headers=["Location", "Retry-After", "X-Request-ID", "Content-Disposition"])

    app.include_router(health.router)
    secured = [Depends(require_api_key)]
    for module in (ingestions, extractions, documents):
        app.include_router(module.router, dependencies=secured)

    if settings.ui_enabled:
        # Static page only; it calls the API with the key the user types in.
        app.mount("/ui", StaticFiles(directory=FRONTEND_DIR, html=True), name="ui")

        @app.get("/", include_in_schema=False)
        def root():
            return RedirectResponse("/ui/")
    return app
