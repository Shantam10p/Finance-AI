"""Content-orientation detection and lossless correction.

Uses PaddlePaddle's standalone document orientation classifier
(PP-LCNet_x1_0_doc_ori, Apache-2.0) in its official ONNX export, run with
onnxruntime. Nothing else from PaddleOCR is installed.

Phase 1 images already have the PDF /Rotate flag applied, so the angle found here
is purely the content's own rotation and is never combined with /Rotate again.
"""

from __future__ import annotations

import hashlib
import logging
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image

logger = logging.getLogger(__name__)

MODEL_URL = ("https://huggingface.co/PaddlePaddle/PP-LCNet_x1_0_doc_ori_onnx/resolve/"
             "7330ab7039123e46af2dc03154b9969aa412c61d/inference.onnx")
MODEL_SHA256 = "af9a0a4f317ff0709ce752067807f819cb15d883f8ecad89f28df1c6ee2d9c92"

# Class i means the content is rotated by ANGLES[i] degrees clockwise
# (verified by rotating known upright pages).
ANGLES = (0, 90, 180, 270)
_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
# Transposes that rotate an image k*90 degrees clockwise, and the exact correction
# (counter-clockwise rotation) for a content angle.
_CLOCKWISE = {1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180, 3: Image.Transpose.ROTATE_90}
_CORRECTION = {90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}


@dataclass(frozen=True)
class OrientationResult:
    angle: int                  # detected clockwise rotation of the content
    confidence: float           # averaged probability of that angle
    margin: float               # lead over the second most likely angle
    probabilities: dict[int, float]
    certain: bool

    def to_dict(self) -> dict:
        return {
            "detected_angle": self.angle,
            "confidence": round(self.confidence, 4),
            "margin": round(self.margin, 4),
            "certain": self.certain,
            "probabilities": {str(k): round(v, 4) for k, v in self.probabilities.items()},
        }


def ensure_model(path: Path) -> Path:
    """Download the official ONNX model once if missing, verifying its SHA-256."""
    if not path.exists():
        logger.info("Downloading orientation model to %s", path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".download")
        urllib.request.urlretrieve(MODEL_URL, tmp)  # noqa: S310 - fixed, pinned URL
        tmp.replace(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != MODEL_SHA256:
        raise RuntimeError(f"Orientation model checksum mismatch for {path}; delete it to re-download.")
    return path


class OrientationClassifier:
    def __init__(self, model_path: Path, min_confidence: float, min_margin: float) -> None:
        options = ort.SessionOptions()
        options.log_severity_level = 3  # silence benign graph-optimisation warnings
        self._session = ort.InferenceSession(str(ensure_model(model_path)), options,
                                             providers=["CPUExecutionProvider"])
        self._input = self._session.get_inputs()[0].name
        self.min_confidence = min_confidence
        self.min_margin = min_margin

    @staticmethod
    def _preprocess(image: Image.Image) -> np.ndarray:
        # Same transforms as the model's inference.yml: resize short side to 256,
        # centre-crop 224, ImageNet normalisation, BGR channel order, CHW.
        w, h = image.size
        scale = 256 / min(w, h)
        image = image.resize((max(224, round(w * scale)), max(224, round(h * scale))), Image.Resampling.BILINEAR)
        w, h = image.size
        left, top = (w - 224) // 2, (h - 224) // 2
        arr = np.asarray(image.crop((left, top, left + 224, top + 224)), dtype=np.float32)[:, :, ::-1]
        return ((arr / 255.0 - _MEAN) / _STD).transpose(2, 0, 1)

    def predict(self, image: Image.Image) -> OrientationResult:
        """Classify the page, averaging predictions over the four 90-degree rotations.

        If the content is at angle a, rotating the input k*90 degrees clockwise makes
        the model see angle a+k, so each prediction is shifted back before averaging.
        """
        rgb = image.convert("RGB")
        batch = np.stack([self._preprocess(rgb if k == 0 else rgb.transpose(_CLOCKWISE[k])) for k in range(4)])
        probs = self._session.run(None, {self._input: batch})[0]
        aligned = np.mean([[probs[k][(j + k) % 4] for j in range(4)] for k in range(4)], axis=0)
        order = np.argsort(aligned)[::-1]
        confidence = float(aligned[order[0]])
        margin = confidence - float(aligned[order[1]])
        return OrientationResult(
            angle=ANGLES[int(order[0])],
            confidence=confidence,
            margin=margin,
            probabilities={ANGLES[i]: float(aligned[i]) for i in range(4)},
            certain=confidence >= self.min_confidence and margin >= self.min_margin,
        )


def correct_orientation(image: Image.Image, angle: int) -> Image.Image:
    """Rotate content found at ``angle`` (clockwise) back upright. Exact: no resampling."""
    return image.transpose(_CORRECTION[angle]) if angle in _CORRECTION else image
