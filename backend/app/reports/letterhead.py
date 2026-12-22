"""Shared official RCPL Letter Pad rendering service for PDF reports.

Reuses the exact Batch Management letterhead branding:
- Logo: frontend/public/roots-company-logo-removebg-preview.png
- Company: ROOTS CAST PRIVATE LIMITED
- Subtitle: COIMBATORE - IMPREGNATION PROCESS MONITORING
- Footer: ROOTS CAST PRIVATE LIMITED (left) and Page N (right)
"""
from __future__ import annotations

from pathlib import Path


def rcpl_logo_path() -> Path:
    return (
        Path(__file__).resolve().parents[3]
        / "frontend"
        / "public"
        / "roots-company-logo-removebg-preview.png"
    )


def build_rcpl_letterhead_flowables(styles) -> list:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image as ReportImage, Paragraph, Table, TableStyle

    if "RCPLCompany" not in styles:
        styles.add(ParagraphStyle(
            name="RCPLCompany",
            parent=styles["Title"],
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=19,
            textColor=colors.HexColor("#222222"),
            alignment=TA_LEFT,
            spaceAfter=2,
        ))
    if "RCPLSub" not in styles:
        styles.add(ParagraphStyle(
            name="RCPLSub",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=11,
            textColor=colors.HexColor("#555555"),
        ))

    logo_path = rcpl_logo_path()
    if logo_path.is_file():
        logo = ReportImage(str(logo_path), width=24 * mm, height=24 * mm)
        logo.hAlign = "LEFT"
        logo_table = Table(
            [[logo, [
                Paragraph("ROOTS CAST PRIVATE LIMITED", styles["RCPLCompany"]),
                Paragraph(
                    "COIMBATORE - IMPREGNATION PROCESS MONITORING",
                    styles["RCPLSub"],
                ),
            ]]],
            colWidths=[30 * mm, 150 * mm],
        )
        logo_table.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ]))
        return [logo_table]

    return [
        Paragraph("ROOTS CAST PRIVATE LIMITED", styles["RCPLCompany"]),
        Paragraph(
            "COIMBATORE - IMPREGNATION PROCESS MONITORING",
            styles["RCPLSub"],
        ),
    ]


def draw_rcpl_footer(canvas, document) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm

    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#666666"))
    canvas.drawString(15 * mm, 9 * mm, "ROOTS CAST PRIVATE LIMITED")
    canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, f"Page {document.page}")
    canvas.restoreState()
