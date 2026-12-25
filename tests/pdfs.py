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
