"""API settings, read from the environment (and .env). Secrets are never printed."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _list(name: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in os.getenv(name, "").split(",") if v.strip())


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    return default if not raw else raw in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


@dataclass(frozen=True)
class ApiSettings:
    data_dir: Path = PROJECT_ROOT / "output" / "api"
    api_keys: tuple[str, ...] = field(default=(), repr=False)   # never printed
    auth_disabled: bool = False          # local development only
    max_upload_mb: int = 50              # per file
    max_files: int = 10                  # per ingestion request
    workers: int = 2                     # extraction jobs running at once; 0 = run inside the request
    cors_origins: tuple[str, ...] = ()
    docs_enabled: bool = True
    ui_enabled: bool = True              # the test page at /ui

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "ApiSettings":
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
        data_dir = os.getenv("API_DATA_DIR", "").strip()
        return cls(
            data_dir=Path(data_dir) if data_dir else cls.data_dir,
            api_keys=_list("API_KEYS"),
            auth_disabled=_bool("API_AUTH_DISABLED", False),
            max_upload_mb=_int("API_MAX_UPLOAD_MB", 50),
            max_files=_int("API_MAX_FILES", 10),
            workers=_int("API_WORKERS", 2),
            cors_origins=_list("API_CORS_ORIGINS"),
            docs_enabled=_bool("API_DOCS_ENABLED", True),
            ui_enabled=_bool("API_UI_ENABLED", True),
        )

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024
