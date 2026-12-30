"""Text from scanned pages, using the Tesseract program. Runs inside the extractor process."""
import io
import logging
import os
import re
import subprocess
from bisect import bisect

import pypdfium2.raw as raw
from PIL import Image

from app import grid

DPI = 200  # in our generated test pages, 150-300 dpi gave similar accuracy
MAX_SIDE = 4000  # pixels, so a poster-sized page cannot use huge amounts of memory
# Below this a number is often wrong. Correctly read numbers almost never score this low, but
# some wrong ones score high, so no warning does not mean every number is right.
UNSURE = 50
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


def read_words(image, mode="3") -> list[dict] | None:
    """Words with their boxes in pixels, or None if Tesseract could not run."""
    png = io.BytesIO()
    image.save(png, "PNG", compress_level=1)
    command = [os.environ.get("TESSERACT_CMD", "tesseract"), "stdin", "stdout",
               "-l", os.environ.get("OCR_LANGUAGES", "hin+eng"), "--psm", mode, "tsv"]
    try:
        done = subprocess.run(command, input=png.getvalue(), capture_output=True, timeout=60,
                              env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    words = []
    for row in done.stdout.decode("utf-8", "replace").splitlines()[1:]:
        # level, page, block, paragraph, line, word, left, top, width, height, confidence, text
        cells = row.split("\t")
        if len(cells) == 12 and cells[0] == "5" and cells[11].strip():
            left, top, width, height = map(int, cells[6:10])
            words.append({"text": cells[11], "line": tuple(cells[2:5]), "left": left, "top": top,
                          "right": left + width, "bottom": top + height,
                          "confidence": float(cells[10])})
    return words


def unsure(words) -> bool:
    """True if a word with a digit in it was read with little confidence."""
    return any(w["confidence"] < UNSURE and any(c.isdigit() for c in w["text"]) for w in words)


def lines_of(words, scale) -> list[dict]:
    lines = {}
    for word in words:
        lines.setdefault(word["line"], []).append(word)
    result = []
    for group in lines.values():
        top = min(w["top"] for w in group) / scale
        bottom = max(w["bottom"] for w in group) / scale
        left = min(w["left"] for w in group) / scale
        right = max(w["right"] for w in group) / scale
        result.append({
            "text": fix_danda(" ".join(w["text"] for w in group)),
            # Box height, not a font size: OCR lines are never taken as headings.
            "size": bottom - top, "bold": False, "top": top, "bottom": bottom,
            "x": (left + right) / 2, "font": "", "ocr": True,
        })
    return result


def read_tables(image, tables, scale):
    """(lines outside the tables, [(box in points, rows)], doubtful numbers), or None if a table cannot be
    read completely."""
    clean = grid.erase_borders(image, round(scale * 72)) or image
    words = read_words(clean)
    if words is None:
        return None
    outside, cells, doubtful = [], [{} for _ in tables], unsure(words)
    for word in words:
        x, y = (word["left"] + word["right"]) / 2, (word["top"] + word["bottom"]) / 2
        for table, found in zip(tables, cells):
            if table.xs[0] < x < table.xs[-1] and table.ys[0] < y < table.ys[-1]:
                found.setdefault((bisect(table.ys, y) - 1, bisect(table.xs, x) - 1), []).append(word["text"])
                break
        else:
            outside.append(word)
    result = []
    for (xs, ys), found in zip(tables, cells):
        rows = []
        for r, (top, bottom) in enumerate(zip(ys, ys[1:])):
            row = []
            for c, (left, right) in enumerate(zip(xs, xs[1:])):
                text = found.get((r, c))
                if not text:
                    cell = clean.crop((left + 5, top + 5, right - 5, bottom - 5))
                    if sum(cell.histogram()[:grid.DARK]) > 20:  # ink that OCR skipped: read it alone
                        again = read_words(cell, "6") or []
                        doubtful = doubtful or unsure(again)
                        text = [w["text"] for w in again]
                        if not text:
                            return None
                row.append(fix_danda(" ".join(text or [])))
            rows.append(row)
        result.append(((xs[0] / scale, ys[0] / scale, xs[-1] / scale, ys[-1] / scale), rows))
    return lines_of(outside, scale), result, doubtful


def read_scan(page) -> dict | None:
    """What OCR finds on the page, or None if Tesseract could not run."""
    scale = min(DPI / 72, MAX_SIDE / max(page.get_size()))
    image = page.render(scale=scale, grayscale=True).to_pil().convert("L")
    unread, plain = False, image
    try:
        angle = grid.skew(image)
        level = image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255) if angle else image
        plain = grid.erase_borders(level, round(scale * 72)) or image
        tables, unread = grid.find_tables(level, round(scale * 72))
        if tables:
            found = read_tables(level, tables, scale)
            if found:
                return {"lines": found[0], "tables": found[1], "table_unread": unread,
                        "doubtful": found[2]}
            unread = True
    except Exception:  # a table is extra: the plain text below must still be read
        logging.getLogger("saarthiai").exception("table reading failed")
        unread = True
    words = read_words(plain)
    if words is None:
        return None
    return {"lines": lines_of(words, scale), "tables": [], "table_unread": unread,
            "doubtful": unsure(words)}
