"""PDF to structured text blocks. Files are opened in a separate process, because a bad PDF may
hang or crash it:

    python -m app.extract count FILE MAX_PAGES      (prints JSON)
    python -m app.extract pages FILE FIRST LAST     (pages FIRST to LAST-1, counting from 0)

Text comes from pdfium. pdfplumber garbles Hindi, so it is only used to find table borders.
"""
import ctypes
import json
import re
import sys
import unicodedata
from collections import Counter
from statistics import median

import pdfplumber
import pypdfium2 as pdfium
import pypdfium2.raw as raw

from app import ocr

LEGACY_HINDI_FONTS = re.compile(r"kruti|devlys|chanakya|walkman|shusha|shivaji", re.I)
# Kept: U+200C and U+200D, which Hindi spelling needs.
INVISIBLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\ufffe\uffff]")
DEVANAGARI_WORD = re.compile(r"\S*[\u0900-\u097f]\S*")
# A symbol in the middle of a Hindi word, or a word starting with a vowel sign.
GARBLED = re.compile(r"[\u0900-\u097f][%*(;<=>@\[\\^~\t\x00-\x1f\ufffd0-9][\u0900-\u097f]|^[\u093a-\u094f]")
SUSPICIOUS = re.compile(
    r"(ignore|disregard|forget)\b.{0,30}\b(previous|above|earlier|prior|all)\b.{0,20}\b(instructions?|rules|prompt)"
    r"|system prompt|you are now\b|do not (tell|inform) the user|<\|?(system|im_start)"
    r"|(पिछले|ऊपर के|सभी)\s.{0,30}(निर्देश|नियम).{0,30}(अनदेखा|भूल|नज़रअंदाज़)",
    re.I,
)


class Rejected(Exception):
    """The file cannot be used. The message is shown to the admin."""


def clean(text: str) -> str:
    # Characters outside the basic plane arrive as two halves. Join them, or saving fails.
    text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return " ".join(INVISIBLE.sub("", unicodedata.normalize("NFC", text)).split())


def visible(image, box, height) -> bool:
    """False if nothing is drawn where the word is: white, transparent or off the page."""
    left, bottom, right, top = box
    area = (int(left), int(height - top), int(right) + 1, int(height - bottom) + 1)
    if area[0] >= image.width or area[1] >= image.height or area[2] <= 0 or area[3] <= 0:
        return False
    low, high = image.crop(area).getextrema()
    return high - low > 12


def drop_overprints(chars) -> list:
    """Some PDFs draw a Hindi syllable twice in the same place ("मुख्य" reads as "मुख्यमु").
    Drop the later copy. Only syllables with a vowel sign or virama, and only if the two overlap."""
    kept, i = [], 0
    while i < len(chars):
        for n in (4, 3, 2):
            copy = chars[i:i + n]
            letters = [c[0] for c in copy]
            if (len(copy) == n and all("\u0900" <= c <= "\u097f" for c in letters)
                    and unicodedata.category(letters[0]) == "Lo"
                    and any(unicodedata.category(c).startswith("M") for c in letters)
                    and any(_covers(kept[j:j + n], copy) for j in range(max(0, len(kept) - 8), len(kept) - n + 1))):
                i += n
                break
        else:
            kept.append(chars[i])
            i += 1
    return kept


def _covers(first, copy) -> bool:
    """The same characters, mostly in the same horizontal place."""
    if [c[0] for c in first] != [c[0] for c in copy]:
        return False
    left, right = min(c[1] for c in copy), max(c[2] for c in copy)
    shared = min(max(c[2] for c in first), right) - max(min(c[1] for c in first), left)
    return shared > 0.5 * (right - left)


def join_chars(chars) -> str:
    """Words in the order they appear on the page, with a space wherever there is a gap.
    A PDF may list characters in any order and leave out spaces.

    chars: (character, left, right, font size, pdfium had a space before it), in pdfium's order.
    """
    chars = drop_overprints(chars)
    gaps = [b[1] - a[2] for a, b in zip(chars, chars[1:]) if not b[4]]
    spacing = max(median(gaps), 0) if gaps else 0  # letter-spaced text has a gap everywhere

    def apart(gap, size, spaced):
        return gap > spacing + 0.15 * size or (spaced and gap > spacing + 0.05 * size)

    runs, previous = [], ""  # [text, left, right, size, space before]
    for char, left, right, size, spaced in chars:
        run = runs[-1] if runs else None
        # A vowel sign or the letter after a virama belongs to the letter before it, wherever
        # its box is (the sign in "कि" is drawn to the left of the letter it follows).
        joined = unicodedata.category(char).startswith("M") or unicodedata.combining(previous or " ") == 9
        if run and (joined or (not apart(left - run[2], size, spaced) and left >= run[1] - 0.3 * size)):
            run[0] += char
            run[1], run[2] = min(run[1], left), max(run[2], right)
        else:
            runs.append([char, left, right, size, spaced])
        previous = char
    runs.sort(key=lambda r: r[1])
    out, edge = "", 0
    for text, left, right, size, spaced in runs:
        out += (" " if out and apart(left - edge, size, spaced) else "") + text
        edge = right
    return out


def line_text(textpage, text, indices) -> str | None:
    """The characters at `indices` as one line, or None if position cannot safely give the order:
    turned text, right-to-left scripts, or characters on more than one line."""
    chars, baselines, last = [], [], None
    for i in indices:
        char = text[i]
        if char.isspace():
            continue
        matrix = raw.FS_MATRIX()
        raw.FPDFText_GetMatrix(textpage, i, matrix)
        x, y = ctypes.c_double(), ctypes.c_double()
        raw.FPDFText_GetCharOrigin(textpage, i, x, y)
        if matrix.a <= 0 or abs(matrix.b) > 0.01 * matrix.a or unicodedata.bidirectional(char) in ("R", "AL"):
            return None
        size = raw.FPDFText_GetFontSize(textpage, i) * abs(matrix.d)
        left, _, right, _ = textpage.get_charbox(i, loose=True)
        spaced = last is not None and any(c.isspace() for c in text[last + 1:i])
        chars.append((char, left, right, size, spaced))
        baselines.append(y.value)
        last = i
    if not chars or max(baselines) - min(baselines) > 0.6 * median(c[3] for c in chars):
        return None
    return join_chars(chars)


def columns_in_order(rows, tables, height):
    """Left column before the right, for a PDF that stores its page row by row.
    rows: the words of each line. Returns the rows and which of "reordered", "unsure" applied."""
    def gaps(row):  # empty stretches too wide to be a space between words
        words = sorted(row, key=lambda w: w[1][0])
        return [(a[1][2], b[1][0]) for a, b in zip(words, words[1:]) if b[1][0] - a[1][2] > 2 * a[2]]

    def in_table(row):
        x = (min(w[1][0] for w in row) + max(w[1][2] for w in row)) / 2
        y = height - (min(w[1][1] for w in row) + max(w[1][3] for w in row)) / 2
        return any(x0 <= x <= x1 and top <= y <= bottom for x0, top, x1, bottom in tables)

    def follows(above, row):
        space = min(w[1][1] for w in above) - max(w[1][3] for w in row)
        return -row[0][2] < space <= 2 * row[0][2]

    out, flags, i = [], set(), 0
    while i < len(rows):
        found = [] if in_table(rows[i]) else gaps(rows[i])
        if not found:
            out.append(rows[i])
            i += 1
            continue
        (low, high), split, end = found[0], [i], i + 1
        while end < len(rows) and follows(rows[end - 1], rows[end]) and not in_table(rows[end]):
            shared = [(max(low, a), min(high, b)) for a, b in gaps(rows[end]) if max(low, a) < min(high, b)]
            middle = (low + high) / 2
            if shared:
                low, high = shared[0]
                split.append(end)
            elif not (all(w[1][2] < middle for w in rows[end]) or all(w[1][0] > middle for w in rows[end])):
                break  # a line across the whole page ends the columns
            end += 1
        if len(split) < 3:
            out.append(rows[i])
            i += 1
            continue
        middle = (low + high) / 2
        sides = [[[w for w in row if (w[1][0] < middle) == left] for row in rows[i:end]] for left in (True, False)]
        # shortcut: two columns of sentences only. Short cells or a third column are left as they
        # are; use real layout detection if the organisation's documents need more.
        prose = all(len(gaps(rows[n])) == 1 for n in split) and all(
            median(len(side[n - i]) for n in split) >= 4 for side in sides)
        out += [row for side in sides for row in side if row] if prose else rows[i:end]
        flags.add("reordered" if prose else "unsure")
        i = end
    return out, sorted(flags)


def read_lines(page, textpage, tables=()):
    """Visible lines in reading order, whether any hidden text was dropped, and what was
    done about columns. tables: their boxes from the top, which are left alone."""
    count = textpage.count_chars()
    if not count:
        return [], False, []
    text = "".join(chr(raw.FPDFText_GetUnicode(textpage, i)) for i in range(count))
    width, height = page.get_size()
    image = page.render(scale=1, grayscale=True).to_pil().convert("L")
    rows, hidden, words = [], False, []

    def end_line():
        if words:
            rows.append(words[:])
            words.clear()

    def as_line(words):
        return {
                "text": clean(line_text(textpage, text, [i for w in words for i in w[5]])
                              or " ".join(w[0] for w in words)),
                "size": median(w[2] for w in words),
                "bold": all(w[3] for w in words),
                "top": height - max(w[1][3] for w in words),
                "bottom": height - min(w[1][1] for w in words),
                "x": sum(w[1][0] + w[1][2] for w in words) / (2 * len(words)),
                "font": words[0][4],
            }

    for match in re.finditer(r"[^\s]+|\n", text):
        if match.group() == "\n":
            end_line()
            continue
        boxes = []
        for i in range(*match.span()):
            box = textpage.get_charbox(i)
            if box[2] > box[0] and box[3] > box[1]:
                boxes.append(box)
        if not boxes:
            continue
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
               max(b[2] for b in boxes), max(b[3] for b in boxes))
        first = match.start()
        matrix = raw.FS_MATRIX()
        raw.FPDFText_GetMatrix(textpage, first, matrix)
        size = raw.FPDFText_GetFontSize(textpage, first) * ((matrix.b ** 2 + matrix.d ** 2) ** 0.5)
        if size < 2 or not visible(image, box, height):
            hidden = True
            continue
        name = ctypes.create_string_buffer(128)
        flags = ctypes.c_int()
        raw.FPDFText_GetFontInfo(textpage, first, name, 128, flags)
        font = name.value.decode("utf-8", "replace")
        bold = raw.FPDFText_GetFontWeight(textpage, first) >= 600 or "bold" in font.lower()
        words.append((match.group(), box, size, bold, font, range(*match.span())))
    end_line()
    rows, flags = columns_in_order(rows, tables, height)
    lines = [as_line(row) for row in rows]
    return [line for line in lines if line["text"]], hidden, flags


def cell_text(textpage, text, centres, left, bottom, right, top) -> str:
    """The text inside one table cell, line by line."""
    lines = [[]]
    for i, char in enumerate(text):
        if char == "\n":
            lines.append([])
        elif centres[i] and left <= centres[i][0] <= right and bottom <= centres[i][1] <= top:
            lines[-1].append(i)
    return clean(" ".join(
        line_text(textpage, text, line) or text[line[0]:line[-1] + 1] for line in lines if line))


def read_tables(plumber_page, textpage):
    """[(bbox from the top, rows)] for bordered tables."""
    if plumber_page.rotation:
        return []
    height, found = plumber_page.height, []
    tables = plumber_page.find_tables()
    if not tables:
        return []
    text = "".join(chr(raw.FPDFText_GetUnicode(textpage, i)) for i in range(textpage.count_chars()))
    centres = []
    for i, char in enumerate(text):
        box = None if char.isspace() else textpage.get_charbox(i)
        centres.append(box and ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
    for table in tables:
        rows = []
        for row in table.rows:
            rows.append([
                cell_text(textpage, text, centres, c[0], height - c[3], c[2], height - c[1]) if c else ""
                for c in row.cells
            ])
        if len(rows) >= 2 and len(rows[0]) >= 2:
            found.append((table.bbox, rows))
    return found


def has_drawings(page) -> bool:
    """A bordered table needs drawn lines. Skipping other pages saves most of the table search."""
    return next(iter(page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH])), None) is not None


def table_text(header, rows) -> str:
    """Every row carries its column names, so a row still makes sense on its own."""
    return "\n".join(
        " | ".join(f"{h}: {v}" if h else v for h, v in zip(header, row) if v) for row in rows if any(row)
    )


def in_margin(page, line) -> bool:
    return line["bottom"] < page["height"] * 0.08 or line["top"] > page["height"] * 0.92


def repeated_margins(pages, body) -> set[str]:
    """Page headers and footers: the same text near the edge on most pages."""
    if len(pages) < 3:
        return set()
    seen = Counter()
    for page in pages:
        # Large text is a title, such as "Chapter 2", even when every page starts with one.
        seen.update({re.sub(r"\d+", "#", l["text"]) for l in page["lines"]
                     if in_margin(page, l) and (l.get("ocr") or l["size"] < body * 1.15)})
    return {text for text, n in seen.items() if n > len(pages) / 2}


def open_pdf(path):
    try:
        return pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        locked = "password" in str(exc).lower()
        raise Rejected("The PDF is password protected." if locked else "The file is damaged or not a PDF.") from None


def count_pages(path, max_pages) -> int:
    pages = len(open_pdf(path))
    if pages > max_pages:
        raise Rejected(f"The PDF has {pages} pages. The limit is {max_pages}.")
    if not pages:
        raise Rejected("The PDF has no pages.")
    return pages


def read_pages(path, first, last) -> list[dict]:
    """What is on each page, as plain data. Only these pages are held in memory."""
    document, pages = open_pdf(path), []
    with pdfplumber.open(path, pages=list(range(first + 1, last + 1))) as plumber:
        for index, plumber_page in zip(range(first, last), plumber.pages):
            page = document[index]
            textpage = page.get_textpage()
            tables = read_tables(plumber_page, textpage) if has_drawings(page) else []
            lines, hidden, columns = read_lines(page, textpage, [box for box, _ in tables])
            scanned = ocr.read_scan(page) if ocr.is_scan(page, lines) else False
            if scanned:
                lines = [{**line, "text": clean(line["text"])} for line in scanned["lines"]]
                tables += [(box, [[clean(cell) for cell in row] for row in rows])
                           for box, rows in scanned["tables"]]
            pages.append({
                "lines": lines,
                "tables": tables,
                "columns": [] if scanned else columns,
                "table_unread": bool(scanned) and scanned["table_unread"],
                "doubtful": bool(scanned) and scanned["doubtful"],
                "height": page.get_size()[1],
                "hidden": hidden,
                "rotated": bool(plumber_page.rotation),
                "ocr": bool(scanned and (scanned["lines"] or scanned["tables"])),
                "ocr_failed": scanned is None,
            })
            plumber_page.close()
            textpage.close()
            page.close()
    return pages


def build_blocks(pages):
    sizes = Counter()
    for page in pages:
        for line in page["lines"]:
            if not line.get("ocr"):
                sizes[round(line["size"])] += len(line["text"])
    body = sizes.most_common(1)[0][0] if sizes else 0
    margins = repeated_margins(pages, body)

    blocks, headings, previous_table = [], [], None  # headings: [(rank, text)]
    for number, page in enumerate(pages, 1):
        items = [("table", bbox[1], rows) for bbox, rows in page["tables"]]
        for line in page["lines"]:
            if (in_margin(page, line) and (line.get("ocr") or line["size"] < body * 1.15)
                    and re.sub(r"\d+", "#", line["text"]) in margins):
                continue
            if any(x0 <= line["x"] <= x1 and top - 2 <= (line["top"] + line["bottom"]) / 2 <= bottom + 2
                   for (x0, top, x1, bottom), _ in page["tables"]):
                continue
            items.append(("line", line["top"], line))
        # Keep pdfium's reading order (it follows columns); only slot the tables in by height.
        ordered = [i for i in items if i[0] == "line"]
        for table in sorted((i for i in items if i[0] == "table"), key=lambda i: i[1]):
            at = next((n for n, i in enumerate(ordered) if i[1] > table[1]), len(ordered))
            ordered.insert(at, table)

        paragraph, last = [], None

        def flush():
            if paragraph:
                blocks.append({"page": number, "kind": "text", "heading": [h for _, h in headings],
                               "content": " ".join(paragraph)})
                paragraph.clear()

        for position, (kind, _, value) in enumerate(ordered):
            if kind == "table":
                flush()
                header, rows = value[0], value[1:]
                # A table at the top of a page continues the one that ended the page before.
                if position == 0 and previous_table and len(previous_table) == len(value[0]):
                    header = previous_table
                    rows = value[1:] if value[0] == previous_table else value
                content = table_text(header, rows)
                if content:
                    blocks.append({"page": number, "kind": "table", "heading": [h for _, h in headings],
                                   "content": content})
                previous_table, last = header, None
                continue
            previous_table = None
            line = value
            bigger = not line.get("ocr") and line["size"] >= body * 1.15
            bold_title = line["bold"] and len(line["text"]) < 80 and not line["text"].endswith((".", "।", ","))
            if (bigger and len(line["text"]) < 150) or bold_title:
                flush()
                rank = line["size"] + (0.1 if line["bold"] else 0)
                while headings and headings[-1][0] <= rank:
                    headings.pop()
                headings.append((rank, line["text"]))
                last = None
                continue
            if last and not -line["size"] <= line["top"] - last["bottom"] <= line["size"]:
                flush()
            paragraph.append(line["text"])
            last = line
        flush()
    if not blocks and headings:  # a document made only of large text
        blocks = [{"page": 1, "kind": "text", "heading": [], "content": " ".join(h for _, h in headings)}]
    return blocks


def finish(pages: list[dict]) -> dict:
    """Put the pages together. Headings, page headers and split tables need the whole document."""
    fonts = {line["font"] for page in pages for line in page["lines"]}
    if any(LEGACY_HINDI_FONTS.search(f) for f in fonts):
        raise Rejected("The PDF uses an old Hindi font (such as Kruti Dev). Save it again with a Unicode font.")
    blocks = build_blocks(pages)
    unread = [n for n, page in enumerate(pages, 1) if page.get("ocr_failed")]
    if not blocks:
        if unread:
            raise Rejected("This PDF is scanned and OCR could not run. Check that Tesseract and its "
                           "Hindi and English languages are installed.")
        raise Rejected("No text was found in this PDF.")
    everything = "\n".join(" ".join([*b["heading"], b["content"]]) for b in blocks)

    warnings = []
    words = DEVANAGARI_WORD.findall(everything)
    broken = sum(1 for w in words if GARBLED.search(w)) / len(words) if words else 0
    if broken > 0.2:
        raise Rejected("The Hindi text in this PDF cannot be read correctly. Export it again from the original file.")
    if broken > 0.01:
        warnings.append("Some Hindi words may be wrong. Check the text preview.")
    lost = [n for n, page in enumerate(pages, 1) if page.get("table_unread")]
    if lost:
        warnings.append(f"A table on page(s) {', '.join(map(str, lost))} could not be read as a table, "
                        "so its values may be out of place. Check the text preview.")
    for flag, message in (
            ("reordered", "Text in two columns on page(s) {} was re-ordered. Check the text preview."),
            ("unsure", "Page(s) {} may have columns or a table without borders. "
                       "Check the order in the text preview.")):
        found = [n for n, page in enumerate(pages, 1) if flag in page.get("columns", ())]
        if found:
            warnings.append(message.format(", ".join(map(str, found))))
    doubtful = [n for n, page in enumerate(pages, 1) if page.get("doubtful")]
    if doubtful:
        warnings.append(f"Some numbers on page(s) {', '.join(map(str, doubtful))} may have been read "
                        "wrongly. Check them against the original.")
    empty = [n for n, page in enumerate(pages, 1) if not page["lines"] and not page["tables"]]
    scanned = sum(1 for page in pages if page.get("ocr"))
    if scanned:
        warnings.append(f"{scanned} page(s) were read by OCR. Check the text preview for mistakes.")
    if unread:
        warnings.append(f"OCR could not run on {len(unread)} scanned page(s), starting at page {unread[0]}.")
    if empty:
        warnings.append(f"No text on {len(empty)} page(s), starting at page {empty[0]}. They may be pictures.")
    if any(page["hidden"] for page in pages):
        warnings.append("Hidden or invisible text was removed.")
    if any(page["rotated"] for page in pages):
        warnings.append("Tables on rotated pages are read as plain text.")
    suspicious = sorted({b["page"] for b in blocks if SUSPICIOUS.search(b["content"])})
    if suspicious:
        warnings.append(f"Text that looks like instructions to an AI is on page(s) {', '.join(map(str, suspicious))}.")
    return {"pages": len(pages), "blocks": blocks, "warnings": warnings}


def extract(path: str, max_pages: int) -> dict:
    """The whole document in one go, for tests and benchmarks."""
    return finish(read_pages(path, 0, count_pages(path, max_pages)))


def main(argv) -> None:
    try:  # Linux only: stop a hostile file from using all memory
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 ** 3,) * 2)
    except (ImportError, ValueError, OSError):
        pass
    command, path, *numbers = argv
    try:
        if command == "count":
            result = {"pages": count_pages(path, int(numbers[0]))}
        else:
            result = {"data": read_pages(path, int(numbers[0]), int(numbers[1]))}
    except Rejected as exc:
        result = {"rejected": str(exc)}
    sys.stdout.buffer.write(json.dumps(result).encode())


if __name__ == "__main__":
    main(sys.argv[1:])
