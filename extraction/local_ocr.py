"""Local extraction with PaddleOCR PP-StructureV3 (layout, OCR, table structure).

Runs fully offline once the models are on disk (``python -m extraction.local_ocr --download``
fetches them once). Paddle is imported lazily, so the gemini mode works without it installed.

The engine is given the *prepared* page image (already orientation-corrected by
orientation.py), with its own document-orientation, unwarping and text-line orientation
models switched off, so orientation is never corrected twice.

Only a compact, JSON-serialisable subset of PP-StructureV3's result is kept
(:func:`reduce_result`); converting it to the common page schema is pure code in
ocr_convert.py and needs no Paddle.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import time
from importlib import metadata
from pathlib import Path

logger = logging.getLogger(__name__)

# Text models. Measured on an i7-1355U (CPU only, 1080x1535 page): the default multilingual
# PP-OCRv5_server_rec took ~3 s per text line (~300 s/page); en_PP-OCRv5_mobile_rec takes
# ~0.06 s per line and read English statement text as well or better. Override with
# LOCAL_OCR_DET_MODEL / LOCAL_OCR_REC_MODEL (e.g. a Devanagari model for Nepali text).
DEFAULT_DET_MODEL = "PP-OCRv5_server_det"
DEFAULT_REC_MODEL = "en_PP-OCRv5_mobile_rec"


def engine_settings() -> dict:
    """Settings that change PP-StructureV3's output; part of the local cache key."""
    return {
        **ENGINE_SETTINGS,
        **PREDICT_SETTINGS,
        "text_detection_model_name": os.getenv("LOCAL_OCR_DET_MODEL", "").strip() or DEFAULT_DET_MODEL,
        "text_recognition_model_name": os.getenv("LOCAL_OCR_REC_MODEL", "").strip() or DEFAULT_REC_MODEL,
    }


ENGINE_SETTINGS = {
    "pipeline": "PP-StructureV3",
    "use_doc_orientation_classify": False,  # orientation.py already corrected the page
    "use_doc_unwarping": False,
    "use_textline_orientation": False,
    "use_seal_recognition": False,
    "use_formula_recognition": False,
    "use_chart_recognition": False,
    "device": "cpu",
}
# Passed to predict(). PP-StructureV3 also has a per-table orientation classifier; it turned an
# upright table on a sample page upside down, and orientation is already handled upstream.
PREDICT_SETTINGS = {"use_table_orientation_classify": False}


class LocalOCRUnavailable(RuntimeError):
    """PaddleOCR is not installed or its models cannot be loaded."""


def engine_versions() -> dict:
    out = {}
    for pkg in ("paddleocr", "paddlex", "paddlepaddle"):
        try:
            out[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            out[pkg] = None
    return out


def engine_fingerprint() -> str:
    material = json.dumps({"settings": engine_settings(), "versions": engine_versions()}, sort_keys=True)
    return hashlib.sha256(material.encode()).hexdigest()[:16]


class LocalOCR:
    """Thin wrapper; the Paddle pipeline is built on first use (it takes ~20-30 s)."""

    def __init__(self, offline: bool = True) -> None:
        self._pipeline = None
        self._offline = offline
        self.settings = engine_settings()

    def _load(self):
        if self._pipeline is not None:
            return self._pipeline
        if self._offline:
            # Skip PaddleX's start-up connectivity check: models are expected on disk.
            os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        try:
            from paddleocr import PPStructureV3
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise LocalOCRUnavailable(
                "PaddleOCR is not installed. Install it with: pip install -r requirements-local.txt") from exc
        kwargs = {k: v for k, v in self.settings.items() if k != "pipeline" and k not in PREDICT_SETTINGS}
        try:
            self._pipeline = PPStructureV3(**kwargs)
        except Exception as exc:  # pragma: no cover
            raise LocalOCRUnavailable(f"Could not load PP-StructureV3 models: {exc}") from exc
        _share_table_ocr(self._pipeline)
        return self._pipeline

    def analyse(self, image_path: Path) -> dict:
        """Run PP-StructureV3 on one prepared page image; returns :func:`reduce_result` output."""
        pipeline = self._load()
        start = time.perf_counter()
        result = pipeline.predict(str(image_path), **PREDICT_SETTINGS)[0]
        reduced = reduce_result(result.json["res"])
        reduced["seconds"] = round(time.perf_counter() - start, 2)
        return reduced


def _share_table_ocr(pipeline) -> None:  # pragma: no cover - depends on PaddleX internals
    """Work around a PaddleX 3.8 bug. With table-orientation classification off, the table
    sub-pipeline never creates the text recogniser it needs to re-read OCR boxes that span
    several cells, and fails with "'NoneType' object has no attribute 'text_rec_model'".
    Give it the page-level OCR pipeline (same detection and recognition models)."""
    try:
        layout = pipeline.paddlex_pipeline._pipeline
        table = layout.table_recognition_pipeline._pipeline
        if table.general_ocr_pipeline is None and layout.general_ocr_pipeline is not None:
            table.general_ocr_pipeline = layout.general_ocr_pipeline
    except AttributeError:
        logger.warning("PaddleX layout changed; table OCR workaround not applied")


def _box(values) -> list[float] | None:
    if values is None:
        return None
    return [round(float(v), 1) for v in list(values)[:4]]


def _overlap(a, b) -> float:
    """Intersection over the smaller box."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / smaller if smaller > 0 else 0.0


def _match_block(cell_boxes, ocr_boxes, table_blocks) -> list[float] | None:
    """The layout table block this table result belongs to, by geometric overlap."""
    boxes = [b for b in cell_boxes if b] or [_box(b) for b in (ocr_boxes or [])]
    if not boxes:
        return None
    extent = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
    scored = [(_overlap(extent, blk["bbox"]), blk) for blk in table_blocks if blk.get("bbox")]
    best = max(scored, key=lambda s: s[0], default=(0.0, None))
    return best[1]["bbox"] if best[0] > 0.5 else extent


def reduce_result(res: dict) -> dict:
    """Keep what extraction needs from a PP-StructureV3 ``result.json['res']`` dict."""
    blocks = [{"label": b.get("block_label"), "bbox": _box(b.get("block_bbox")),
               "content": b.get("block_content") or ""} for b in res.get("parsing_res_list", [])]
    table_blocks = [b for b in blocks if b["label"] == "table"]
    tables = []
    for t in res.get("table_res_list", []):
        ocr = t.get("table_ocr_pred") or {}
        cell_boxes = [_box(c) for c in t.get("cell_box_list") or []]
        tables.append({
            "html": t.get("pred_html") or "",
            "bbox": _match_block(cell_boxes, ocr.get("rec_boxes"), table_blocks),
            "cell_boxes": cell_boxes,
            "ocr": {"texts": list(ocr.get("rec_texts") or []),
                    "scores": [round(float(s), 4) for s in ocr.get("rec_scores") or []],
                    "boxes": [_box(b) for b in ocr.get("rec_boxes") or []]},
        })
    # table_res_list is not in reading order: order tables like their layout blocks.
    block_index = {tuple(b["bbox"]): i for i, b in enumerate(table_blocks) if b["bbox"]}
    tables.sort(key=lambda t: (block_index.get(tuple(t["bbox"] or ()), len(block_index)), (t["bbox"] or [0, 0])[1]))
    overall = res.get("overall_ocr_res") or {}
    return {
        "width": res.get("width"),
        "height": res.get("height"),
        "blocks": blocks,  # reading order; table blocks included (their content is the HTML)
        "tables": tables,
        "ocr": {"texts": list(overall.get("rec_texts") or []),
                "scores": [round(float(s), 4) for s in overall.get("rec_scores") or []],
                "boxes": [_box(b) for b in overall.get("rec_boxes") or []]},
        "layout": [{"label": b.get("label"), "score": round(float(b.get("score", 0)), 3),
                    "bbox": _box(b.get("coordinate"))} for b in (res.get("layout_det_res") or {}).get("boxes", [])],
    }


def _download_models() -> None:  # pragma: no cover - network
    """Fetch the PP-StructureV3 models once (public model weights only; no documents are sent)."""
    LocalOCR(offline=False)._load()
    print("PP-StructureV3 models are installed; local mode now runs offline.")


if __name__ == "__main__":  # pragma: no cover
    parser = argparse.ArgumentParser(description="PaddleOCR PP-StructureV3 model setup.")
    parser.add_argument("--download", action="store_true", help="Download the models (one-time, needs internet).")
    if parser.parse_args().download:
        _download_models()
