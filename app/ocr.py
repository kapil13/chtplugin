"""Text from scanned pages, using the Tesseract program. Runs inside the extractor process."""
import io
import logging
import os
import re
import subprocess

import pypdfium2.raw as raw
from PIL import Image

from app import grid

DPI = 200  # in our generated test pages, 150-300 dpi gave similar accuracy
MAX_SIDE = 4000  # pixels, so a poster-sized page cannot use huge amounts of memory
FEW_CHARS = 50  # a scan may still carry a typed page number or stamp
# Tesseract often reads the Hindi full stop as a bar.
# shortcut: only at the end of a line; a bar in mid-line may be a real separator.
BAR_AFTER_HINDI = re.compile(r"(?<=[\u0900-\u0963\u0971-\u097f]) ?\|$")


def fix_danda(text: str) -> str:
    return BAR_AFTER_HINDI.sub("\u0964", text)


def is_scan(page, lines) -> bool:
    """Almost no typed text, and pictures over at least half the page."""
    if sum(len(line["text"]) for line in lines) >= FEW_CHARS:
        return False
    area = 0
    for image in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = image.get_bounds()
        area += (right - left) * (top - bottom)
    width, height = page.get_size()
    return area >= width * height / 2


def read_scan(page) -> list[dict] | None:
    """Lines found on the page, or None if Tesseract could not run."""
    scale = min(DPI / 72, MAX_SIDE / max(page.get_size()))
    image = page.render(scale=scale, grayscale=True).to_pil().convert("L")
    try:
        angle = grid.skew(image)
        level = image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255) if angle else image
        image = grid.erase_borders(level, round(scale * 72)) or image
    except Exception:  # only a cleanup: the page as scanned must still be read
        logging.getLogger("saarthiai").exception("border removal failed")
    png = io.BytesIO()
    image.save(png, "PNG", compress_level=1)
    command = [os.environ.get("TESSERACT_CMD", "tesseract"), "stdin", "stdout",
               "-l", os.environ.get("OCR_LANGUAGES", "hin+eng"), "tsv"]
    try:
        done = subprocess.run(command, input=png.getvalue(), capture_output=True, timeout=60,
                              env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    lines = {}
    for row in done.stdout.decode("utf-8", "replace").splitlines()[1:]:
        # level, page, block, paragraph, line, word, left, top, width, height, confidence, text
        cells = row.split("\t")
        if len(cells) == 12 and cells[0] == "5" and cells[11].strip():
            lines.setdefault(tuple(cells[2:5]), []).append(cells)
    result = []
    for words in lines.values():
        top = min(int(w[7]) for w in words) / scale
        bottom = max(int(w[7]) + int(w[9]) for w in words) / scale
        left = min(int(w[6]) for w in words) / scale
        right = max(int(w[6]) + int(w[8]) for w in words) / scale
        result.append({
            "text": fix_danda(" ".join(w[11] for w in words)),
            # Box height, not a font size: OCR lines are never taken as headings.
            "size": bottom - top, "bold": False, "top": top, "bottom": bottom,
            "x": (left + right) / 2, "font": "", "ocr": True,
        })
    return result
