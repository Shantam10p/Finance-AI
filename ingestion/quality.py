"""Basic, non-destructive image quality measurements.

Metrics are computed on a greyscale copy; the stored image is never modified.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from PIL import Image

from .config import PipelineConfig


@dataclass(frozen=True)
class QualityMetrics:
    blur_score: float     # variance of the Laplacian; lower means blurrier
    brightness: float     # mean grey level, 0 (black) .. 255 (white)
    contrast: float       # standard deviation of grey levels (RMS contrast)
    dynamic_range: float  # 99.5th minus 0.5th grey-level percentile (ink-to-paper spread)

    def to_dict(self) -> dict:
        return {k: round(v, 2) for k, v in asdict(self).items()}


def measure_quality(image: Image.Image) -> QualityMetrics:
    grey = np.asarray(image.convert("L"), dtype=np.float32)
    # 4-neighbour Laplacian, same kernel as OpenCV's cv2.Laplacian(ksize=1).
    laplacian = (
        grey[:-2, 1:-1] + grey[2:, 1:-1] + grey[1:-1, :-2] + grey[1:-1, 2:] - 4.0 * grey[1:-1, 1:-1]
    )
    return QualityMetrics(
        blur_score=float(laplacian.var()) if laplacian.size else 0.0,
        brightness=float(grey.mean()),
        contrast=float(grey.std()),
        dynamic_range=float(np.subtract(*np.percentile(grey, [99.5, 0.5]))),
    )


def quality_warnings(metrics: QualityMetrics, estimated_dpi: float, config: PipelineConfig) -> list[str]:
    warnings: list[str] = []
    if estimated_dpi < config.very_low_dpi_threshold:
        warnings.append("very_low_resolution")
    elif estimated_dpi < config.low_dpi_threshold:
        warnings.append("low_resolution")
    if metrics.blur_score < config.blur_threshold:
        warnings.append("possible_blur")
    if metrics.dynamic_range < config.min_dynamic_range:
        warnings.append("low_contrast")
    if metrics.brightness < config.dark_threshold:
        warnings.append("too_dark")
    elif metrics.brightness > config.bright_threshold:
        warnings.append("nearly_blank_or_washed_out")
    return warnings
