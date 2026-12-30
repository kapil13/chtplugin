"""Small PDFs for tests."""
from fpdf import FPDF


def new_pdf() -> FPDF:
    pdf = FPDF()
    pdf.set_font("helvetica", size=11)
    pdf.add_page()
    return pdf


def line(pdf, text, size=11):
    pdf.set_font("helvetica", size=size)
    pdf.cell(0, 8, text, new_x="LMARGIN", new_y="NEXT")


def simple(path, text="The library opens at 8 am."):
    pdf = new_pdf()
    line(pdf, text)
    pdf.output(str(path))
    return path


def handwritten(path, operators, width=None):
    """A one-page PDF with exactly these text operators, for layouts fpdf will not produce."""
    content = f"BT /F1 11 Tf 50 700 Td {operators} ET".encode()
    widths = f"/FirstChar 32/LastChar 126/Widths[{' '.join([str(width)] * 95)}]" if width else ""
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]"
               b"/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
               f"<</Type/Font/Subtype/Type1/BaseFont/Helvetica{widths}>>".encode(),
               b"<</Length %d>>stream\n%s\nendstream" % (len(content), content)]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    path.write_bytes(out + b"xref\n0 6\n0000000000 65535 f \n" + table
                     + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % len(out))
    return path
