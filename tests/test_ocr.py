import shutil
import subprocess
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageDraw, ImageFont

from app import extract, ocr
from tests.pdfs import line, new_pdf

FIXTURES = Path(__file__).parent / "fixtures"
TESSERACT = shutil.which("tesseract")
LANGUAGES = subprocess.run([TESSERACT, "--list-langs"], capture_output=True, text=True).stdout.split() if TESSERACT else []


def needs(language):
    return pytest.mark.skipif(language not in LANGUAGES, reason=f"Tesseract '{language}' is not installed")


def scan(tmp_path, image, typed=None):
    """A PDF whose page is one picture, like a scanner makes."""
    pdf = new_pdf()
    pdf.image(image, x=0, y=0, w=pdf.w, h=pdf.h)
    if typed:
        line(pdf, typed)
    pdf.output(str(tmp_path / "scan.pdf"))
    return str(tmp_path / "scan.pdf")


def english():
    image = Image.new("L", (1240, 1754), 255)
    ImageDraw.Draw(image).text((100, 300), "The library opens at eight.", fill=0, font=ImageFont.load_default(48))
    return image


@pytest.mark.parametrize("read, expected", [
    ("मना है |", "मना है।"),
    ("विषय है|", "विषय है।"),
    ("है । अगला वाक्य है |", "है । अगला वाक्य है।"),
    ("Theory | 3 hours", "Theory | 3 hours"),
    ("Total |", "Total |"),
    ("शुल्क | 450", "शुल्क | 450"),
])
def test_a_bar_at_the_end_of_hindi_is_a_full_stop(read, expected):
    assert ocr.fix_danda(read) == expected


@needs("eng")
def test_english_scan_is_read(tmp_path, monkeypatch):
    monkeypatch.setenv("OCR_LANGUAGES", "eng")
    result = extract.extract(scan(tmp_path, english()), 10)
    assert "library opens at eight" in result["blocks"][0]["content"]
    assert result["blocks"][0]["heading"] == []
    assert any("read by OCR" in w for w in result["warnings"])


@needs("hin")
def test_hindi_scan_is_read(tmp_path):
    page = pdfium.PdfDocument(FIXTURES / "hindi.pdf")[0].render(scale=200 / 72, grayscale=True).to_pil()
    text = " ".join(b["content"] for b in extract.extract(scan(tmp_path, page), 10)["blocks"])
    assert any("\u0900" <= c <= "\u097f" for c in text)


def test_scan_without_tesseract_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("TESSERACT_CMD", str(tmp_path / "missing"))
    with pytest.raises(extract.Rejected, match="OCR could not run"):
        extract.extract(scan(tmp_path, english()), 10)


def test_typed_page_with_a_background_picture_is_not_ocred(tmp_path, monkeypatch):
    monkeypatch.setenv("TESSERACT_CMD", str(tmp_path / "missing"))
    typed = "This sentence was typed, so the text layer is used and OCR is not needed."
    result = extract.extract(scan(tmp_path, Image.new("L", (600, 800), 255), typed), 10)
    assert result["blocks"] and result["warnings"] == []


@pytest.mark.parametrize("text, confidence, warned", [
    ("00", 0, True), ("४५०", 30, True), ("100", 96, False), ("word", 0, False),
])
def test_an_unsure_number_is_reported(tmp_path, monkeypatch, text, confidence, warned):
    word = {"text": text, "line": ("1",), "left": 10, "top": 10, "right": 90, "bottom": 40,
            "confidence": confidence}
    monkeypatch.setattr(ocr, "read_words", lambda *args: [word])
    warnings = extract.extract(scan(tmp_path, english()), 1)["warnings"]
    assert any("Some numbers on page(s) 1" in w for w in warnings) == warned
