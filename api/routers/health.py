"""Liveness and readiness probes (no authentication, no customer data)."""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, Response

from extraction import ExtractionConfig
from spreadsheet import DEFAULT_TEMPLATE

from ..deps import get_store
from ..models import Health, Readiness
from ..store import Store

router = APIRouter(tags=["Health"])


@router.get("/healthz", response_model=Health, summary="Liveness")
def healthz():
    return {"status": "ok"}


@router.get("/readyz", response_model=Readiness, responses={503: {"model": Readiness}}, summary="Readiness")
def readyz(response: Response, store: Store = Depends(get_store)):
    checks = {
        "data_dir_writable": os.access(store.root, os.W_OK),
        "spreadsheet_template": DEFAULT_TEMPLATE.is_file(),
        "orientation_model": ExtractionConfig().orientation_model.is_file(),
        "gemini_key_configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),   # whether set, never the key
    }
    ready = all(checks.values())
    if not ready:
        response.status_code = 503
    from .. import __version__
    return {"status": "ready" if ready else "not_ready", "checks": checks, "version": __version__}
