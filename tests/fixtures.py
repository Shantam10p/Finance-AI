"""Builders for synthetic test PDFs (reportlab is a test-only dependency)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

PAGE_W, PAGE_H = A4  # 595.27 x 841.89 pt


def make_scan_jpeg(path: Path, size: tuple[int, int] = (1240, 1754), quality: int = 85) -> Path:
    """A synthetic 'scanned statement': off-white paper, dark text rows and table rules."""
    image = Image.new("RGB", size, (236, 234, 240))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=max(12, size[0] // 50))
    w, h = size
    draw.text((w * 0.25, h * 0.05), "STATEMENT OF FINANCIAL POSITION", fill=(20, 20, 20), font=font)
    for row in range(28):
        y = h * 0.12 + row * h * 0.028
        draw.line([(w * 0.08, y), (w * 0.92, y)], fill=(60, 60, 60), width=2)
        draw.text((w * 0.1, y + 4), f"Line item {row + 1:02d}", fill=(15, 15, 15), font=font)
        draw.text((w * 0.65, y + 4), f"{(row + 1) * 1234567.89:,.2f}", fill=(15, 15, 15), font=font)
    draw.ellipse([w * 0.6, h * 0.85, w * 0.75, h * 0.85 + w * 0.15], outline=(40, 40, 160), width=4)
    image.save(path, "JPEG", quality=quality)
    return path


def _full_page_image(c: canvas.Canvas, jpeg: Path) -> None:
    c.drawImage(str(jpeg), 0, 0, width=PAGE_W, height=PAGE_H)


def digital_pdf(path: Path, logo: Path) -> Path:
    """Text-based financial statement page plus a small logo image."""
    c = canvas.Canvas(str(path), pagesize=A4)
    c.drawImage(str(logo), 40, PAGE_H - 90, width=60, height=60)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(120, PAGE_H - 60, "Statement of Profit or Loss")
    c.setFont("Helvetica", 10)
    for i, (label, value) in enumerate([("Revenue", "12,500,000.00"), ("Cost of sales", "(8,200,000.00)"),
                                        ("Gross profit", "4,300,000.00"), ("Net profit", "2,703,279.39")]):
        y = PAGE_H - 140 - i * 20
        c.drawString(60, y, label)
        c.drawRightString(520, y, value)
        c.line(55, y - 5, 525, y - 5)
    c.showPage()
    c.setFont("Helvetica", 10)
    c.drawString(60, PAGE_H - 60, "Notes to the financial statements - page two")
    c.save()
    return path


def scanned_ocr_pdf(path: Path, jpeg: Path, text_under_image: bool = False) -> Path:
    """Full-page scan with an OCR text layer: invisible text on top, or visible text hidden underneath."""
    c = canvas.Canvas(str(path), pagesize=A4)
    text = c.beginText(80, PAGE_H - 120)
    text.setFont("Helvetica", 10)
    if not text_under_image:
        _full_page_image(c, jpeg)
        text.setTextRenderMode(3)  # invisible, as written by OCR tools
    for row in range(5):
        text.textLine(f"Line item {row + 1:02d}    {(row + 1) * 1234567.89:,.2f}")
    c.drawText(text)
    if text_under_image:
        _full_page_image(c, jpeg)
    c.save()
    return path


def split_scan_pdf(path: Path, jpeg: Path, tmp: Path) -> Path:
    """One scanned page stored as two horizontal strips (common with some scanners)."""
    src = Image.open(jpeg)
    w, h = src.size
    top, bottom = tmp / "strip_top.jpg", tmp / "strip_bottom.jpg"
    src.crop((0, 0, w, h // 2)).save(top, quality=95)
    src.crop((0, h // 2, w, h)).save(bottom, quality=95)
    c = canvas.Canvas(str(path), pagesize=A4)
    c.drawImage(str(top), 0, PAGE_H / 2, width=PAGE_W, height=PAGE_H / 2)
    c.drawImage(str(bottom), 0, 0, width=PAGE_W, height=PAGE_H / 2)
    c.save()
    return path


def mixed_pdf(path: Path, jpeg: Path) -> Path:
    """Native text in the top half, a scanned image in the bottom half."""
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica", 12)
    c.drawString(60, PAGE_H - 80, "Management commentary (native text)")
    c.drawImage(str(jpeg), 40, 40, width=PAGE_W - 80, height=PAGE_H * 0.55)
    c.save()
    return path


def rotated_scan_pdf(path: Path, jpeg: Path) -> Path:
    """Full-page portrait scan on a page carrying /Rotate 90 (set with pypdf, since
    reportlab's setPageRotation also swaps the MediaBox)."""
    from pypdf import PdfReader, PdfWriter

    plain = path.with_name(path.stem + "_plain.pdf")
    c = canvas.Canvas(str(plain), pagesize=A4)
    _full_page_image(c, jpeg)
    c.save()
    writer = PdfWriter(clone_from=PdfReader(plain))
    writer.pages[0].rotate(90)
    writer.write(path)
    return path


def cropped_scan_pdf(path: Path, jpeg: Path) -> Path:
    """Full-page scan on a page whose CropBox hides a 40-point band on each side."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import RectangleObject

    plain = path.with_name(path.stem + "_plain.pdf")
    c = canvas.Canvas(str(plain), pagesize=A4)
    _full_page_image(c, jpeg)
    c.save()
    writer = PdfWriter(clone_from=PdfReader(plain))
    writer.pages[0].cropbox = RectangleObject([40, 40, PAGE_W - 40, PAGE_H - 40])
    writer.write(path)
    return path


def scan_with_vector_overlay_pdf(path: Path, jpeg: Path) -> Path:
    """Full-page scan with a vector box drawn on top (e.g. a digitally added mark)."""
    c = canvas.Canvas(str(path), pagesize=A4)
    _full_page_image(c, jpeg)
    c.setStrokeColorRGB(1, 0, 0)
    c.setLineWidth(4)
    c.rect(300, 100, 200, 120)
    c.save()
    return path


def nested_form_scan_pdf(path: Path, jpeg: Path) -> Path:
    """Full-page scan drawn from inside a Form XObject."""
    c = canvas.Canvas(str(path), pagesize=A4)
    c.beginForm("scanform")
    c.drawImage(str(jpeg), 0, 0, width=PAGE_W, height=PAGE_H)
    c.endForm()
    c.doForm("scanform")
    c.save()
    return path


def encrypted_pdf(path: Path, user_password: str, owner_password: str = "owner") -> Path:
    from reportlab.lib.pdfencrypt import StandardEncryption

    enc = StandardEncryption(userPassword=user_password, ownerPassword=owner_password, canPrint=1)
    c = canvas.Canvas(str(path), pagesize=A4, encrypt=enc)
    c.drawString(60, PAGE_H - 60, "Confidential balance sheet")
    c.save()
    return path


def small_logo(path: Path) -> Path:
    img = Image.new("RGB", (120, 120), (255, 255, 255))
    ImageDraw.Draw(img).ellipse([10, 10, 110, 110], fill=(0, 70, 140))
    img.save(path, "JPEG", quality=90)
    return path

