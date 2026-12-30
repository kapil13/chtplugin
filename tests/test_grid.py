"""Tables on scanned pages."""
import pytest
from PIL import Image, ImageDraw, ImageFont

from app import extract, grid
from tests.test_ocr import needs, scan

ROWS = [["Course", "Seats", "Fee"], ["BA", "120", "12000"], ["BSc", "60", "18750"]]


def page(rows=ROWS, merged=False, tilt=0.0, line=0, paper=255):
    """A scanned page: a sentence, then a ruled table."""
    image = Image.new("L", (1654, 2339), paper)
    draw, font = ImageDraw.Draw(image), ImageFont.load_default(34)
    draw.text((150, 200), "Fees are paid every year.", fill=0, font=font)
    xs, ys = [150, 600, 1000, 1400], [400 + 90 * n for n in range(len(rows) + 1)]
    for y in ys:
        draw.line([(xs[0], y), (xs[-1], y)], fill=line, width=3)
    for n, x in enumerate(xs):
        top = ys[1] if merged and n == 2 else ys[0]  # the first row spans two columns
        draw.line([(x, top), (x, ys[-1])], fill=line, width=3)
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            draw.text((xs[c] + 30, ys[r] + 25), value, fill=0, font=font)
    return image.rotate(tilt, Image.Resampling.BICUBIC, fillcolor=255) if tilt else image


def found(image):
    angle = grid.skew(image)
    return grid.find_tables(image.rotate(angle, fillcolor=255) if angle else image, 200)


@pytest.mark.parametrize("tilt", [0, 0.6, -1.4])
def test_a_complete_grid_is_found_even_when_the_scan_is_tilted(tilt):
    tables, unread = found(page(tilt=tilt))
    assert [(len(t.xs), len(t.ys)) for t in tables] == [(4, 4)] and not unread


@pytest.mark.parametrize("line, paper", [(170, 255), (215, 255), (150, 215)])
def test_faint_borders_and_grey_paper(line, paper):
    tables, unread = found(page(line=line, paper=paper, tilt=0.6))
    assert [(len(t.xs), len(t.ys)) for t in tables] == [(4, 4)] and not unread


def test_grey_paper_alone_is_not_a_table():
    assert found(Image.new("L", (1654, 2339), 200)) == ([], False)


@needs("eng")
def test_faint_table_is_read_as_a_table(tmp_path, monkeypatch):
    monkeypatch.setenv("OCR_LANGUAGES", "eng")
    result = extract.extract(scan(tmp_path, page(line=185, tilt=0.6)), 1)
    assert "Course: BSc | Seats: 60 | Fee: 18750" in result["blocks"][-1]["content"]


def test_merged_cells_are_reported_not_guessed():
    assert found(page(merged=True)) == ([], True)


def test_underlines_and_frames_are_not_tables():
    image = Image.new("L", (1654, 2339), 255)
    draw = ImageDraw.Draw(image)
    for y in (300, 360, 420):
        draw.line([(150, y), (1400, y)], fill=0, width=3)
    draw.rectangle([150, 600, 1400, 900], outline=0, width=3)
    assert found(image) == ([], False)


def test_lone_underlines_are_not_erased():
    image = Image.new("L", (1654, 2339), 255)
    ImageDraw.Draw(image).line([(150, 300), (1400, 300)], fill=0, width=3)
    assert grid.erase_borders(image, 200) is None


@needs("eng")
@pytest.mark.parametrize("merged, tilt", [(False, 0), (True, 0), (True, 0.8)])
def test_no_row_of_a_bordered_table_is_lost(tmp_path, monkeypatch, merged, tilt):
    monkeypatch.setenv("OCR_LANGUAGES", "eng")
    text = str(extract.extract(scan(tmp_path, page(merged=merged, tilt=tilt)), 1)["blocks"])
    assert all(value in text for row in ROWS[1:] for value in row)


@needs("eng")
@pytest.mark.parametrize("tilt", [0, 0.8])
def test_scanned_table_keeps_each_value_with_its_column(tmp_path, monkeypatch, tilt):
    monkeypatch.setenv("OCR_LANGUAGES", "eng")
    result = extract.extract(scan(tmp_path, page(tilt=tilt)), 1)
    assert [b["kind"] for b in result["blocks"]] == ["text", "table"]
    assert result["blocks"][1]["content"] == (
        "Course: BA | Seats: 120 | Fee: 12000\nCourse: BSc | Seats: 60 | Fee: 18750")


@needs("eng")
def test_unreadable_table_keeps_its_text_and_warns(tmp_path, monkeypatch):
    monkeypatch.setenv("OCR_LANGUAGES", "eng")
    result = extract.extract(scan(tmp_path, page(merged=True)), 1)
    assert "18750" in str(result["blocks"])
    assert any("could not be read as a table" in w for w in result["warnings"])


@needs("eng")
def test_a_table_fault_does_not_lose_the_page(tmp_path, monkeypatch):
    def broken(*args):
        raise RuntimeError("broken")

    monkeypatch.setenv("OCR_LANGUAGES", "eng")
    monkeypatch.setattr(grid, "find_tables", broken)
    result = extract.extract(scan(tmp_path, page()), 1)
    assert "18750" in str(result["blocks"])
    assert any("could not be read as a table" in w for w in result["warnings"])
