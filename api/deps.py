"""Shared dependencies for the routers."""

from __future__ import annotations

from fastapi import Request

from .services import ExtractionJobs
from .settings import ApiSettings
from .store import Store


def get_store(request: Request) -> Store:
    return request.app.state.store


def get_jobs(request: Request) -> ExtractionJobs:
    return request.app.state.jobs


def get_settings(request: Request) -> ApiSettings:
    return request.app.state.settings
