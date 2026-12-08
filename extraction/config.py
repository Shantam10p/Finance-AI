"""Phase 2 settings. Secrets and model choice come from the environment (.env);
processing thresholds are plain defaults that can be overridden in code."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = "gemini-3.5-flash-lite"

# Extraction modes (EXTRACTION_MODE in .env, or --mode on the command line):
#   gemini - every non-blank page goes to Gemini (the original Phase 2 pipeline)
#   local  - PaddleOCR PP-StructureV3 only; nothing leaves the machine, no API key needed
#   hybrid - native text or PaddleOCR first; Gemini only where deterministic checks require it
MODES = ("gemini", "local", "hybrid")
DEFAULT_MODE = "gemini"


def mode_from_env(env_file: Path | None = None) -> str:
    load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
    mode = os.getenv("EXTRACTION_MODE", "").strip().lower() or DEFAULT_MODE
    if mode not in MODES:
        raise ValueError(f"EXTRACTION_MODE must be one of {', '.join(MODES)} (got '{mode}')")
    return mode


def _float_env(name: str, default: float | None) -> float | None:
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else default


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


@dataclass(frozen=True)
class GeminiSettings:
    api_key: str | None = field(repr=False, default=None)  # never printed
    model: str = DEFAULT_MODEL
    # USD per 1M tokens, standard paid tier (Google pricing page, Dec 2026).
    # Thinking tokens are billed as output. Set to empty in .env to disable cost estimates.
    input_price_per_million: float | None = 0.30
    output_price_per_million: float | None = 2.50
    max_attempts: int = 3                 # per API call, for rate limits / server errors
    timeout_seconds: int = 120
    thinking_level: str | None = None     # e.g. "minimal", "low"; None = model default
    media_resolution: str | None = None   # e.g. "MEDIA_RESOLUTION_HIGH"; None = model default

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> "GeminiSettings":
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
        return cls(
            api_key=os.getenv("GEMINI_API_KEY", "").strip() or None,
            model=os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL,
            input_price_per_million=_float_env("GEMINI_INPUT_PRICE_PER_MILLION", 0.30),
            output_price_per_million=_float_env("GEMINI_OUTPUT_PRICE_PER_MILLION", 2.50),
            max_attempts=_int_env("GEMINI_MAX_ATTEMPTS", 3),
            timeout_seconds=_int_env("GEMINI_TIMEOUT_SECONDS", 120),
            thinking_level=os.getenv("GEMINI_THINKING_LEVEL", "").strip() or None,
            media_resolution=os.getenv("GEMINI_MEDIA_RESOLUTION", "").strip() or None,
        )


@dataclass(frozen=True)
class ExtractionConfig:
    # --- Orientation (PP-LCNet_x1_0_doc_ori, averaged over 4 rotations) --------
    orientation_model: Path = PROJECT_ROOT / "models" / "PP-LCNet_x1_0_doc_ori" / "inference.onnx"
    # Correct only when the averaged top probability and its lead over the runner-up
    # are both high. The model is trained with label smoothing, so ~0.92 is its
    # ceiling; the 38 benchmark pages scored >= 0.68 with a lead >= 0.45.
    orientation_min_confidence: float = 0.60
    orientation_min_margin: float = 0.30

    # --- Blank page detection -------------------------------------------------
    blank_max_ink_fraction: float = 0.0005   # share of clearly dark pixels

    # --- Routing for digital pages ---------------------------------------------
    narrative_max_amounts: int = 6           # fewer amounts than this -> narrative text
    table_orphan_number_ratio: float = 0.20  # numeric lines without a label
    table_min_consistent_ratio: float = 0.60 # lines sharing the most common amount count
    min_text_chars_for_text_route: int = 40
    ocr_text_min_chars: int = 50             # include an OCR layer as a hint above this

    # --- Text-route validation (triggers one image fallback) -----------------
    min_amount_coverage: float = 0.80        # extracted amounts / amounts in the text
    max_unmatched_amount_ratio: float = 0.10 # extracted amounts not found in the text

    # --- Local OCR (PaddleOCR PP-StructureV3) ----------------------------------
    # Cells whose OCR recognition score is below this are flagged needs_review.
    # A high score is NOT treated as proof that a figure is right.
    ocr_review_confidence: float = 0.95

    # --- Hybrid quality gate (deterministic; see hybrid.py) ---------------------
    # Structured OCR text is sent to Gemini instead of the image only when all hold:
    hybrid_min_numeric_confidence: float = 0.97   # lowest OCR score of any figure on the page
    hybrid_max_review_cells: int = 0              # cells flagged needs_review by ocr_convert
    hybrid_min_consistent_rows: float = 0.90      # table rows with the full column count
    # A page with no table, at most this many figures and this mean OCR confidence is
    # accepted from local OCR alone (narrative text: auditor's report, policies, ...).
    hybrid_narrative_max_amounts: int = 6
    hybrid_narrative_min_confidence: float = 0.90
