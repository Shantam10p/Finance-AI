"""Exceptions raised by the ingestion pipeline.

Each error carries a stable machine-readable ``code`` (stored in the manifest and
usable by later phases) plus a human-readable message.
"""

from __future__ import annotations


class IngestionError(Exception):
    """Base class for all pipeline errors."""

    code: str = "ingestion_error"

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code

    @property
    def message(self) -> str:
        return str(self)

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


class DocumentValidationError(IngestionError):
    """The input file cannot be processed (missing, not a PDF, encrypted, corrupted...)."""

    code = "validation_error"


class OutputExistsError(IngestionError):
    """The output folder for this document already exists and overwrite was not requested."""

    code = "output_exists"
