from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fixtures import make_scan_jpeg, small_logo  # noqa: E402

SAMPLES = ROOT / "samples"


@pytest.fixture
def scan_jpeg(tmp_path: Path) -> Path:
    return make_scan_jpeg(tmp_path / "scan.jpg")


@pytest.fixture
def logo_jpeg(tmp_path: Path) -> Path:
    return small_logo(tmp_path / "logo.jpg")


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    return tmp_path / "output"


@pytest.fixture(autouse=True)
def _default_mode(monkeypatch):
    """Tests choose their extraction mode explicitly; a local .env must not change it."""
    monkeypatch.setenv("EXTRACTION_MODE", "gemini")
