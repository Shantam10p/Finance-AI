"""Tunable settings for the ingestion pipeline.

All thresholds live here so they can be calibrated against real bank documents
without touching the processing code.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class PipelineConfig:
    # --- Rendering -------------------------------------------------------------
    # Default resolution for rendered pages (digital / mixed / fallback pages).
    render_dpi: int = 200
    # Scanned pages that must be rendered use the scan's native resolution (no
    # upscaling). Mixed pages use max(render_dpi, native scan DPI) so neither the
    # vector text nor the scan loses detail. Both are capped by max_render_dpi.
    max_render_dpi: int = 600

    # --- Classification --------------------------------------------------------
    # Fraction of the visible page area covered by images above which the page is
    # considered image-dominated (i.e. a scan).
    full_page_image_coverage: float = 0.85
    # A page with native text whose images cover at least this fraction is "mixed"
    # rather than "digital" (logos, signatures and stamps stay well below this).
    mixed_image_coverage: float = 0.25
    # Pages with fewer non-whitespace characters than this are treated as having no text.
    min_text_chars: int = 1
    # Share of the text (by characters) that must be invisible or hidden beneath
    # the scan for an image-dominated page to count as "scanned + OCR".
    ocr_hidden_text_ratio: float = 0.9

    # --- Embedded image extraction --------------------------------------------
    # Allowed relative difference between the image's pixel aspect ratio and the
    # aspect ratio of the area it is drawn into on the page.
    aspect_ratio_tolerance: float = 0.02
    # Before keeping an embedded image, compare it against a low-resolution render
    # of the full page; fall back to rendering if they disagree (catches clipping,
    # masks, decode arrays, overlays and annotations that pdfium does not expose).
    verify_embedded: bool = True
    verify_render_dpi: int = 50
    # Both images are lightly blurred before comparison so that resampling differences
    # along text edges cancel out, while real discrepancies (missing stamps, clipping,
    # inversion, wrong rotation) remain. Calibrated on the two benchmark documents:
    # genuine pages score mean <= 2.7 with no outliers; a missing stamp ~0.003.
    verify_blur_radius: float = 1.5
    verify_max_mean_diff: float = 4.0          # mean absolute grey-level difference (0-255)
    verify_outlier_level: int = 64             # grey-level difference counted as an outlier
    verify_max_outlier_fraction: float = 0.001

    # --- Quality warnings ------------------------------------------------------
    low_dpi_threshold: float = 150.0
    very_low_dpi_threshold: float = 100.0
    blur_threshold: float = 100.0            # variance of Laplacian below this -> possible blur
    # Ink-to-paper spread (99.5th - 0.5th grey-level percentile). Global standard deviation
    # is not used for this warning because it is low on any sparse page with crisp text.
    # Benchmark pages measure 163-237; a synthetically faded copy of one measured 48.
    min_dynamic_range: float = 100.0
    dark_threshold: float = 90.0             # mean grey level
    bright_threshold: float = 250.0          # mean grey level (near-blank / washed out)

    def to_dict(self) -> dict:
        return asdict(self)
