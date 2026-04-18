from __future__ import annotations

from datetime import datetime
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "chat-history.md"
TARGET = ROOT / "annotations.pdf"


def draw_page_header(pdf: canvas.Canvas, page_number: int, title: str) -> None:
    width, height = letter
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(54, height - 42, title)
    pdf.setFont("Helvetica", 9)
    pdf.drawRightString(width - 54, height - 42, f"Page {page_number}")
    pdf.line(54, height - 48, width - 54, height - 48)


def draw_page_footer(pdf: canvas.Canvas) -> None:
    width, _ = letter
    pdf.setFont("Helvetica", 8)
    pdf.drawString(54, 28, f"Generated {datetime.now().astimezone().isoformat(timespec='seconds')}")
    pdf.drawRightString(width - 54, 28, str(TARGET))


def export_pdf(source: Path, target: Path) -> None:
    text = source.read_text(encoding="utf-8").splitlines()

    pdf = canvas.Canvas(str(target), pagesize=letter)
    width, height = letter
    left_margin = 54
    right_margin = 54
    top_margin = 62
    bottom_margin = 42
    usable_width = width - left_margin - right_margin
    font_name = "Courier"
    font_size = 9
    leading = 12
    page_number = 1

    def begin_page() -> float:
        draw_page_header(pdf, page_number, "Mini-Gradescope Chat History")
        pdf.setFont(font_name, font_size)
        return height - top_margin - 18

    y = begin_page()

    for raw_line in text:
        line = raw_line.rstrip("\n")
        wrapped_lines = simpleSplit(line, font_name, font_size, usable_width) if line else [""]

        for wrapped_line in wrapped_lines:
            if y <= bottom_margin + leading:
                draw_page_footer(pdf)
                pdf.showPage()
                page_number += 1
                y = begin_page()

            pdf.drawString(left_margin, y, wrapped_line)
            y -= leading

    draw_page_footer(pdf)
    pdf.save()


if __name__ == "__main__":
    export_pdf(SOURCE, TARGET)
