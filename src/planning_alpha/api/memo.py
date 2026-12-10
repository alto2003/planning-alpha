"""Investment committee memo as a PDF: the same numbers as the app, written for a finance reader."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from planning_alpha.api.labels import eur, mult, pct

INK = colors.HexColor("#14241D")
MUTED = colors.HexColor("#5B6B63")
RULE = colors.HexColor("#D5DCD6")
WASH = colors.HexColor("#EEF2EE")
MOSS = colors.HexColor("#178A55")
HEATHER = colors.HexColor("#934395")
GORSE = colors.HexColor("#B07A0C")

_FONT_DIR = Path(__file__).parent / "static" / "fonts"


def _fonts() -> tuple[str, str]:
    """Use the app's own typeface when its static TTFs are bundled, else Helvetica."""
    regular, bold = _FONT_DIR / "MonaSans-Regular.ttf", _FONT_DIR / "MonaSans-SemiBold.ttf"
    if regular.exists() and bold.exists():
        if "Mona" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("Mona", str(regular)))
            pdfmetrics.registerFont(TTFont("Mona-Bold", str(bold)))
        return "Mona", "Mona-Bold"
    return "Helvetica", "Helvetica-Bold"


def _styles(body: str, bold: str) -> dict[str, ParagraphStyle]:
    return {
        "title": ParagraphStyle("t", fontName=bold, fontSize=20, leading=24, textColor=INK),
        "sub": ParagraphStyle("s", fontName=body, fontSize=10, leading=14, textColor=MUTED),
        "h2": ParagraphStyle(
            "h", fontName=bold, fontSize=12, leading=16, textColor=INK, spaceBefore=10, spaceAfter=4
        ),
        "body": ParagraphStyle(
            "b", fontName=body, fontSize=9.5, leading=13.5, textColor=INK, alignment=TA_LEFT
        ),
        "small": ParagraphStyle("x", fontName=body, fontSize=8, leading=11, textColor=MUTED),
        "flag": ParagraphStyle("f", fontName=bold, fontSize=9.5, leading=13, textColor=HEATHER),
    }


def _table(
    rows: list[list[str]], widths: list[float], body: str, bold: str, first_col_left: bool = True
) -> Table:
    t = Table(rows, colWidths=widths, hAlign="LEFT")
    style = [
        ("FONT", (0, 0), (-1, 0), bold, 8.5),
        ("FONT", (0, 1), (-1, -1), body, 9),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("TEXTCOLOR", (0, 1), (-1, -1), INK),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, RULE),
        ("LINEBELOW", (0, 1), (-1, -1), 0.3, RULE),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    if not first_col_left:
        style.append(("ALIGN", (0, 0), (0, -1), "RIGHT"))
    t.setStyle(TableStyle(style))
    return t


def _histogram(
    hist: dict[str, list[Any]], body: str, width: float = 170 * mm, height: float = 38 * mm
) -> Drawing:
    edges, counts = hist["edges"], hist["counts"]
    d = Drawing(width, height + 14)
    top = max(counts) or 1
    n = len(counts)
    bw = width / n
    for i, c in enumerate(counts):
        h = height * c / top
        fill = HEATHER if edges[i + 1] <= 1.0 else MOSS
        d.add(Rect(i * bw + 0.8, 12, bw - 1.6, h, fillColor=fill, strokeColor=None))
    d.add(Line(0, 12, width, 12, strokeColor=RULE, strokeWidth=0.6))
    for tick in (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0):
        x = width * tick / 3.0
        label = f"{tick:.1f}x" + ("+" if tick == 3.0 else "")
        d.add(
            String(
                min(max(x, 8), width - 12),
                1,
                label,
                fontName=body,
                fontSize=7,
                fillColor=MUTED,
                textAnchor="middle",
            )
        )
    return d


def build_memo(
    out: dict[str, Any],
    manifest: dict[str, Any],
    approval_card: dict[str, Any],
    timing_card: dict[str, Any],
) -> bytes:
    body, bold = _fonts()
    st = _styles(body, bold)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="Planning Alpha IC memo",
        author="Planning Alpha",
    )
    pl, cases, sim = out["planning"], out["cases"], out.get("simulation", {})
    story: list[Any] = []

    where = pl.get("description") or f"Custom deal, {pl.get('council')}"
    story += [
        Paragraph("Investment committee memo", st["title"]),
        Spacer(1, 3),
        Paragraph(f"{where[:260]}", st["sub"]),
        Paragraph(
            f"{pl.get('council')}"
            + (f", {pl['units']} homes" if pl.get("units") else "")
            + (f", application {pl['app_id']}" if pl.get("app_id") else "")
            + f". Prepared {datetime.now(UTC):%d %B %Y}.",
            st["sub"],
        ),
    ]
    if manifest.get("data") == "synthetic":
        story += [
            Spacer(1, 6),
            Paragraph(
                "Demo data: built on made-up planning records to show how the tool works. "
                "Do not use these numbers for an investment decision.",
                st["flag"],
            ),
        ]

    story += [Paragraph("In brief", st["h2"])]
    story += [Paragraph(f"• {line}", st["body"]) for line in out["headline"]]

    key = [
        ["", "Value", "What it means"],
        ["Asking price", eur(out["deal"]["price"]), "Price in the deal terms"],
        [
            f"Max bid for {pct(out['target_irr'], 0)}",
            eur(out["max_bid"]),
            "Fixed plan, odds-weighted",
        ],
        ["Max bid, simulated", eur(sim.get("max_bid")), "Allows for timing and price risk"],
        ["Approval odds", pct(pl["p_approval"], 0), f"Source: {pl['odds_source']}"],
        ["Decision within 12 months", pct(pl["p_decided_12m"], 0), "From the timing model"],
        ["Odds-weighted IRR", pct(cases["weighted"]["irr"]), "Fixed plan"],
        ["Expected IRR, simulated", pct(sim.get("expected_irr")), "Average of all outcomes"],
        [
            "Chance of loss",
            pct(sim.get("chance_of_loss", cases["weighted"]["chance_of_loss"]), 0),
            "Equity gets back less than it put in",
        ],
    ]
    story += [
        Paragraph("Key numbers", st["h2"]),
        _table(key, [52 * mm, 32 * mm, 86 * mm], body, bold),
    ]

    rows = [["Outcome", "Equity in", "Equity out", "Profit", "Multiple", "IRR"]]
    for name, label in [
        ("approval", "If approved"),
        ("refusal", "If refused"),
        ("weighted", "Odds-weighted"),
    ]:
        c = cases[name]
        rows.append(
            [
                label,
                eur(c["equity_in"]),
                eur(c["equity_out"]),
                eur(c["profit"]),
                mult(c["multiple"]),
                pct(c["irr"]),
            ]
        )
    story += [
        KeepTogether(
            [
                Paragraph("Returns by planning outcome (fixed plan)", st["h2"]),
                _table(rows, [34 * mm, 27 * mm, 27 * mm, 27 * mm, 25 * mm, 25 * mm], body, bold),
            ]
        )
    ]
    delays = out.get("approval_irr_if_delayed", {})
    story += [
        Spacer(1, 4),
        Paragraph(
            f"If approval comes 6 months late the approved-case IRR falls to "
            f"{pct(delays.get('6m'))}; 12 months late, {pct(delays.get('12m'))}.",
            st["small"],
        ),
    ]

    if sim:
        mp, ip = sim["multiple_percentiles"], sim["irr_percentiles"]
        rng = [
            ["", "Bad case P5", "P25", "Middle P50", "P75", "Good case P95"],
            ["Multiple", *[mult(mp[k]) for k in ("p5", "p25", "p50", "p75", "p95")]],
            ["IRR", *[pct(ip.get(k)) for k in ("p5", "p25", "p50", "p75", "p95")]],
        ]
        story += [
            KeepTogether(
                [
                    Paragraph(f"Range of outcomes ({sim['paths']:,} simulated paths)", st["h2"]),
                    _histogram(sim["multiple_histogram"], body),
                    Paragraph(
                        "Equity multiple across paths. Purple = loss (below 1.0x), green = gain.",
                        st["small"],
                    ),
                    Spacer(1, 4),
                    _table(rng, [26 * mm, 29 * mm, 27 * mm, 29 * mm, 27 * mm, 32 * mm], body, bold),
                ]
            )
        ]
        act = sim["refusal_action"]
        story += [
            Paragraph("After a refusal", st["h2"]),
            Paragraph(
                f"Best response chosen per path: sell {pct(act['sell'], 0)}, appeal "
                f"{pct(act['appeal'], 0)}, redesign {pct(act['redesign'], 0)} of all paths. "
                f"Having these choices is worth {eur(sim['value_of_flexibility_eur'])} today "
                f"versus always selling.",
                st["body"],
            ),
        ]
        lp = sim["lp"]
        story += [
            Paragraph("Fund view (LP / GP)", st["h2"]),
            Paragraph(
                f"Middle-case LP IRR {pct(lp['median_irr'])}. Chance the LPs miss the 8% preferred "
                f"return: {pct(lp['chance_misses_pref'], 0)}. Average GP promote "
                f"{eur(lp['mean_gp_promote_eur'])}.",
                st["body"],
            ),
        ]

    if pl.get("drivers"):
        drv = [["What moves the approval odds", "This site", "Typical", "Effect on odds"]]
        for d in pl["drivers"]:
            val = d["value"]
            drv.append(
                [
                    d["label"],
                    "n/a" if val is None else f"{val:.2f}",
                    f"{d['typical']:.2f}",
                    f"{d['effect'] * 100:+.1f} pts",
                ]
            )
        story += [
            KeepTogether(
                [
                    Paragraph("Planning view", st["h2"]),
                    _table(drv, [80 * mm, 28 * mm, 28 * mm, 34 * mm], body, bold),
                ]
            )
        ]

    a_test, t_test = approval_card.get("test", {}), timing_card.get("test", {})
    gates = {**approval_card.get("gates", {}), **timing_card.get("gates", {})}
    passed = sum(1 for v in gates.values() if v)
    story += [
        Paragraph("How far to trust the models", st["h2"]),
        Paragraph(
            f"Approval model ({approval_card.get('chosen', 'n/a')}) on years it never saw: AUC "
            f"{a_test.get('auc', 'n/a')} (0.5 = coin toss, 1.0 = perfect), largest gap between "
            f"predicted and actual approval in any band {pct(a_test.get('max_decile_gap'))}. "
            f"Timing model concordance {t_test.get('concordance', 'n/a')}. "
            f"Quality checks passed: {passed} of {len(gates)}. Data snapshot "
            f"{str(manifest.get('snapshot', ''))[:10]}, model version {manifest.get('version')}.",
            st["body"],
        ),
    ]
    story += [
        Spacer(1, 8),
        Paragraph(
            "Sources: Irish Planning Applications (Department of Housing, CC BY 4.0); Strategic "
            "Housing Development applications (An Coimisiún Pleanála). Personal details of "
            "applicants are never collected. This memo is decision support, not investment advice; "
            "values, costs and odds should be checked against a valuer, planning consultant and "
            "lender.",
            st["small"],
        ),
    ]

    def footer(canvas: Any, _doc: Any) -> None:
        canvas.saveState()
        canvas.setFont(body, 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 10 * mm, "Planning Alpha")
        canvas.drawRightString(190 * mm, 10 * mm, f"Page {canvas.getPageNumber()}")
        canvas.setStrokeColor(GORSE)
        canvas.setLineWidth(1.2)
        canvas.line(20 * mm, 287 * mm, 40 * mm, 287 * mm)
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
