"""Phase 1: financial document ingestion and preprocessing."""

__version__ = "0.1.0"

from .config import PipelineConfig  # noqa: E402
from .errors import DocumentValidationError, IngestionError, OutputExistsError  # noqa: E402
from .pipeline import process_document  # noqa: E402

__all__ = [
    "PipelineConfig",
    "IngestionError",
    "DocumentValidationError",
    "OutputExistsError",
    "process_document",
    "__version__",
]
