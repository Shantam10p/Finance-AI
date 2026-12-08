"""Acceptance criterion 6: password-protected and corrupted PDFs return clear errors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fixtures import digital_pdf, encrypted_pdf
from ingestion import DocumentValidationError, OutputExistsError, process_document
from ingestion.validation import validate_pdf


def _expect(path: Path, code: str) -> DocumentValidationError:
    with pytest.raises(DocumentValidationError) as info:
        validate_pdf(path)
    assert info.value.code == code
    assert str(info.value)  # human-readable message present
    return info.value


def test_missing_file(tmp_path):
    _expect(tmp_path / "nope.pdf", "file_not_found")


def test_directory_instead_of_file(tmp_path):
    _expect(tmp_path, "not_a_file")


def test_empty_file(tmp_path):
    p = tmp_path / "empty.pdf"
    p.write_bytes(b"")
    _expect(p, "empty_file")


def test_not_a_pdf(tmp_path):
    p = tmp_path / "statement.pdf"
    p.write_text("this is really a text file", encoding="utf-8")
    _expect(p, "not_a_pdf")


def test_corrupted_pdf(tmp_path):
    p = tmp_path / "corrupt.pdf"
    p.write_bytes(b"%PDF-1.7\n" + bytes(range(256)) * 40 + b"\n%%EOF")
    err = _expect(p, "corrupted_pdf")
    assert "not a valid PDF" in str(err)


def test_password_protected_pdf(tmp_path):
    p = encrypted_pdf(tmp_path / "locked.pdf", user_password="secret")
    err = _expect(p, "password_protected")
    assert "password" in str(err).lower()


def test_owner_password_only_opens_with_warning(tmp_path):
    p = encrypted_pdf(tmp_path / "restricted.pdf", user_password="")
    doc = validate_pdf(p)
    try:
        assert doc.total_pages == 1
        assert "encrypted_without_user_password" in doc.warnings
    finally:
        doc.close()


def test_failed_document_writes_failed_manifest(tmp_path, out_dir):
    p = encrypted_pdf(tmp_path / "locked.pdf", user_password="secret")
    with pytest.raises(DocumentValidationError):
        process_document(p, out_dir, document_id="locked")
    manifest = json.loads((out_dir / "locked" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed"
    assert manifest["error"]["code"] == "password_protected"
    assert (out_dir / "locked" / "original.pdf").read_bytes() == p.read_bytes()


def test_hash_and_page_count(tmp_path, logo_jpeg):
    import hashlib

    p = digital_pdf(tmp_path / "digital.pdf", logo_jpeg)
    doc = validate_pdf(p)
    try:
        assert doc.total_pages == 2
        assert doc.file_hash == hashlib.sha256(p.read_bytes()).hexdigest()
    finally:
        doc.close()


def test_existing_output_requires_overwrite(tmp_path, out_dir, logo_jpeg):
    p = digital_pdf(tmp_path / "digital.pdf", logo_jpeg)
    process_document(p, out_dir, document_id="doc")
    with pytest.raises(OutputExistsError):
        process_document(p, out_dir, document_id="doc")
    assert process_document(p, out_dir, document_id="doc", overwrite=True)["status"] == "completed"


def test_overwrite_refuses_foreign_folder(tmp_path, out_dir, logo_jpeg):
    p = digital_pdf(tmp_path / "digital.pdf", logo_jpeg)
    (out_dir / "doc").mkdir(parents=True)
    (out_dir / "doc" / "keep.txt").write_text("not ours")
    with pytest.raises(OutputExistsError):
        process_document(p, out_dir, document_id="doc", overwrite=True)
    assert (out_dir / "doc" / "keep.txt").exists()
