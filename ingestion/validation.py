"""File validation: existence, PDF signature, hashing, encryption and corruption checks."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from .errors import DocumentValidationError

logger = logging.getLogger(__name__)

# The PDF spec allows the "%PDF-" signature to appear within the first 1024 bytes.
_PDF_SIGNATURE = b"%PDF-"
_SIGNATURE_WINDOW = 1024

_PDFIUM_ERRORS = {
    pdfium_c.FPDF_ERR_FILE: ("unreadable_file", "The file could not be opened or read."),
    pdfium_c.FPDF_ERR_FORMAT: ("corrupted_pdf", "The file is not a valid PDF or is too damaged to repair."),
    pdfium_c.FPDF_ERR_PASSWORD: ("password_protected", "The PDF is password-protected; a password is required to open it."),
    pdfium_c.FPDF_ERR_SECURITY: ("unsupported_encryption", "The PDF uses an unsupported security handler."),
    pdfium_c.FPDF_ERR_PAGE: ("corrupted_pdf", "The PDF page tree is missing or damaged."),
}


@dataclass
class ValidatedDocument:
    """A PDF that passed validation, held in memory together with its open pdfium handle."""

    source_path: Path
    data: bytes
    file_hash: str
    file_size: int
    total_pages: int
    pdf_version: str | None
    pdf: pdfium.PdfDocument
    warnings: list[str] = field(default_factory=list)

    def close(self) -> None:
        self.pdf.close()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_input_file(path: Path) -> bytes:
    """Read the input file, raising a descriptive error if it is missing or unreadable."""
    if not path.exists():
        raise DocumentValidationError(f"Input file does not exist: {path}", "file_not_found")
    if not path.is_file():
        raise DocumentValidationError(f"Input path is not a file: {path}", "not_a_file")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise DocumentValidationError(f"Input file could not be read: {exc}", "unreadable_file") from exc
    if not data:
        raise DocumentValidationError(f"Input file is empty: {path}", "empty_file")
    return data


def validate_pdf(path: Path) -> ValidatedDocument:
    """Validate a PDF and open it.

    The whole file is read into memory once: the same bytes are hashed, parsed and
    copied to the output, so the hash always describes exactly what was processed
    and the source file is never opened for writing.
    """
    data = read_input_file(path)
    return validate_pdf_bytes(data, path)


def validate_pdf_bytes(data: bytes, source_path: Path) -> ValidatedDocument:
    if _PDF_SIGNATURE not in data[:_SIGNATURE_WINDOW]:
        raise DocumentValidationError(
            f"File is not a PDF (no '%PDF-' signature found): {source_path.name}", "not_a_pdf"
        )

    file_hash = sha256_bytes(data)
    warnings: list[str] = []

    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        code, reason = _PDFIUM_ERRORS.get(
            getattr(exc, "err_code", None), ("corrupted_pdf", "PDFium could not parse the file.")
        )
        raise DocumentValidationError(f"{reason} ({source_path.name}: {exc})", code) from exc

    try:
        # Required before pages are loaded so filled-in form fields are rendered too.
        pdf.init_forms()
        total_pages = len(pdf)
        if total_pages <= 0:
            raise DocumentValidationError(f"The PDF contains no pages: {source_path.name}", "no_pages")

        # Encrypted with an empty user password (owner/permission password only):
        # it opens fine, but record it because it is unusual for customer uploads.
        if pdfium_c.FPDF_GetSecurityHandlerRevision(pdf) != -1:
            warnings.append("encrypted_without_user_password")

        version = pdf.get_version()
        pdf_version = f"{version // 10}.{version % 10}" if version else None
        if b"%%EOF" not in data[-2048:]:
            warnings.append("missing_eof_marker")
    except DocumentValidationError:
        pdf.close()
        raise

    logger.info("Validated %s: %d pages, sha256=%s", source_path.name, total_pages, file_hash[:12])
    return ValidatedDocument(
        source_path=source_path,
        data=data,
        file_hash=file_hash,
        file_size=len(data),
        total_pages=total_pages,
        pdf_version=pdf_version,
        pdf=pdf,
        warnings=warnings,
    )
