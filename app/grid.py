"""Find ruled tables in a picture of a page. Only complete grids are accepted: with merged or
broken cells a value could land in the wrong column, so those are reported, not guessed."""
import re
from itertools import groupby
from typing import NamedTuple

from PIL import Image, ImageDraw

DARK = 160  # grey level below which a pixel counts as ink
FAINT = 25  # grey levels darker than the paper that still make a border line
NEAR = 8  # pixels within which two line ends or positions are the same


class Table(NamedTuple):
    xs: list  # column borders, left to right
    ys: list  # row borders, top to bottom


def skew(image) -> float:
    """The small turn, in degrees, that makes the page's horizontal lines level."""
    small = image.resize((800, max(1, image.height * 800 // image.width)))
    ink = small.point(lambda v: 255 if v < DARK else 0)

    def sharpness(angle):
        rows = ink.rotate(angle).resize((1, ink.height), Image.Resampling.BOX).tobytes()
        return sum(v * v for v in rows)

    return max((a / 5 for a in range(-15, 16)), key=lambda a: (sharpness(a), -abs(a)))


def lines_ink(image):
    """1 where a pixel could belong to a border. Borders are often light grey, and scanned
    paper is often not white, so the limit follows the page's most common grey level."""
    counts = image.histogram()
    limit = max(range(256), key=counts.__getitem__) - FAINT
    return image.point(lambda v: 1 if v < limit else 0)


def segments(ink, shortest) -> list[tuple[int, int, int]]:
    """Straight runs of ink along the rows, as (position, start, end). Thick lines count once."""
    data, width, found = ink.tobytes(), ink.width, []
    pattern = re.compile(b"\\x01{%d,}" % shortest)
    for y in range(ink.height):
        for run in pattern.finditer(data, y * width, (y + 1) * width):
            start, end = run.start() - y * width, run.end() - y * width
            for n, (last, s, e) in enumerate(found):
                if y - last <= 3 and abs(s - start) <= NEAR and abs(e - end) <= NEAR:
                    found[n] = (y, min(s, start), max(e, end))
                    break
            else:
                found.append((y, start, end))
    return found


def find_tables(image, dpi) -> tuple[list[Table], bool]:
    """(tables, True if there is also a ruled area that could not be read as a table)."""
    ink = lines_ink(image)
    across = segments(ink, dpi)  # an inch or more
    down = segments(ink.transpose(Image.Transpose.TRANSPOSE), dpi // 5)  # taller than a letter
    tables, irregular = [], False
    widths = []  # groups of horizontal lines that start and end together
    for y, start, end in sorted(across):
        for group in widths:
            if abs(group[0][1] - start) <= NEAR and abs(group[0][2] - end) <= NEAR:
                group.append((y, start, end))
                break
        else:
            widths.append([(y, start, end)])
    for group in widths:
        left, right = group[0][1], group[0][2]
        bands = []  # (top, bottom, vertical lines that cross the whole band)
        for (top, _, _), (bottom, _, _) in zip(group, group[1:]):
            inside = [(x, s, e) for x, s, e in down
                      if left - NEAR <= x <= right + NEAR and s < bottom - NEAR and e > top + NEAR]
            full = sorted(x for x, s, e in inside if s <= top + NEAR and e >= bottom - NEAR)
            partial = any(s > top + NEAR or e < bottom - NEAR for x, s, e in inside
                          if min(e, bottom) - max(s, top) > (bottom - top) * 0.8)
            bands.append((top, bottom, full, partial))
        for boxed, run in groupby(bands, key=lambda b: len(b[2]) >= 2):
            run = list(run)
            columns = max((len(b[2]) for b in run), default=0)
            if not boxed or columns < 3:
                continue  # underlines, or a frame around a paragraph
            same = all(len(b[2]) == columns and not b[3]
                       and all(abs(x - y) <= NEAR for x, y in zip(b[2], run[0][2])) for b in run)
            if same and len(run) >= 2:
                tables.append(Table(run[0][2], [b[0] for b in run] + [run[-1][1]]))
            else:
                irregular = True
    # Lines inside a table's area that did not become part of it mean merged cells.
    for table in tables:
        for y, start, end in across:
            if (table.ys[0] + NEAR < y < table.ys[-1] - NEAR and start >= table.xs[0] - NEAR
                    and end <= table.xs[-1] + NEAR and all(abs(y - row) > NEAR for row in table.ys)):
                irregular = True
                tables = [t for t in tables if t != table]
                break
    return tables, irregular


def erase_borders(image, dpi):
    """The page without the lines of boxes and tables, or None if it has none. OCR can skip
    whole rows of a bordered table. Lone underlines stay: they often cross Hindi vowel signs."""
    ink = lines_ink(image)
    across = segments(ink, dpi)
    down = segments(ink.transpose(Image.Transpose.TRANSPOSE), dpi // 2)
    crossed, upright = set(), []
    for x, top, bottom in down:
        touching = {(y, a, b) for y, a, b in across
                    if top - NEAR <= y <= bottom + NEAR and a - NEAR <= x <= b + NEAR}
        if touching:
            crossed |= touching
            upright.append((x, top, bottom))
    if not upright:
        return None
    clean = image.copy()
    draw = ImageDraw.Draw(clean)
    for x, top, bottom in upright:
        draw.line([(x, top - 4), (x, bottom + 4)], fill=255, width=9)
    for y, a, b in crossed:
        draw.line([(a - 4, y), (b + 4, y)], fill=255, width=9)
    return clean
