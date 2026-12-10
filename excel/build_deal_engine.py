"""Build excel/planning_alpha_deal_engine.xlsx: the Phase 1 deal model, all formulas.

Run:  python excel/build_deal_engine.py  &&  python <xlsx skill>/scripts/recalc.py <file>

Every number on the model sheets is a formula fed by the Inputs sheet, so changing an input
re-runs the whole deal. tests/engine/test_excel_tieout.py reads the recalculated file and checks
that the Python engine gives the same answers to the euro.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.worksheet import Worksheet

OUT = Path(__file__).with_name("planning_alpha_deal_engine.xlsx")
MONTHS = 60  # model supports holds of up to 60 months
FIRST_COL = 3  # column C holds month 0
LAST_COL = FIRST_COL + MONTHS  # column of month 60
GRID_ROWS = 21

FONT = "Arial"
BLUE = Font(name=FONT, color="0000FF")
BLACK = Font(name=FONT, color="000000")
GREEN = Font(name=FONT, color="008000")
BOLD = Font(name=FONT, bold=True)
TITLE = Font(name=FONT, bold=True, size=14, color="1F4E79")
HEAD = Font(name=FONT, bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F4E79")
SECTION_FILL = PatternFill("solid", fgColor="DDEBF7")
INPUT_FILL = PatternFill("solid", fgColor="FFFF00")
OK_FILL = PatternFill("solid", fgColor="E2EFDA")
THIN = Side(style="thin", color="BFBFBF")
TOP_BORDER = Border(top=THIN)

EUR = '€#,##0;(€#,##0);"-"'
PCT = '0.0%;(0.0%);"-"'
PCT2 = "0.00%"
MULT = '0.00"x"'
INT = "0"
DATE = "dd-mmm-yyyy"
MONTH_FMT = "mmm-yy"


def col(i: int) -> str:
    return str(get_column_letter(i))


def rng(row: int, sheet: str = "") -> str:
    prefix = f"'{sheet}'!" if sheet else ""
    return f"{prefix}${col(FIRST_COL)}${row}:${col(LAST_COL)}${row}"


def name(wb: Workbook, ref_name: str, sheet: str, cell: str) -> None:
    wb.defined_names[ref_name] = DefinedName(ref_name, attr_text=f"'{sheet}'!{cell}")


def style_all(ws: Worksheet) -> None:
    for row in ws.iter_rows():
        for c in row:
            if c.font is None or c.font.name != FONT:
                c.font = Font(
                    name=FONT,
                    bold=c.font.bold if c.font else False,
                    color=c.font.color if c.font else None,
                    size=c.font.size if c.font else 10,
                )


# --------------------------------------------------------------------------- Inputs
INPUTS: list[tuple[str, str, object, str, str, str]] = [
    # (section or name, label, value, format, unit/notes, comment)
    ("#", "Deal", None, "", "", ""),
    ("Price", "Purchase price", 8_000_000, EUR, "EUR", "Illustrative. Corrected brief, Dec 2026."),
    (
        "AcqCosts",
        "Acquisition costs (stamp duty, legal, fees)",
        500_000,
        EUR,
        "EUR",
        "Illustrative.",
    ),
    ("LoanToValue", "Loan to value (share of purchase price)", 0.60, PCT, "", "Illustrative."),
    (
        "RateAnnual",
        "Interest rate (annual, simple)",
        0.065,
        PCT2,
        "",
        "Illustrative. Charged monthly at rate / 12.",
    ),
    (
        "InterestPaid",
        "Interest paid in cash? (1 = paid, 0 = rolled into loan)",
        1,
        INT,
        "switch",
        "1: equity pays interest each month. 0: interest is added to the loan and repaid at exit.",
    ),
    (
        "Hold",
        "Hold period (months; sale happens in this month)",
        30,
        INT,
        "months",
        "Up to 60, including any delay below.",
    ),
    (
        "StartDate",
        "Deal start date (month 0)",
        datetime(2027, 1, 1),
        DATE,
        "date",
        "Used only for XIRR dates.",
    ),
    ("#", "Planning and construction spend", None, "", "", ""),
    ("PlanSpend", "Planning and design spend (total)", 1_000_000, EUR, "EUR", "Illustrative."),
    ("SpendStart", "Planning spend: first month", 1, INT, "month", ""),
    (
        "SpendEnd",
        "Planning spend: last month",
        12,
        INT,
        "month",
        "Spent evenly before the planning decision.",
    ),
    (
        "ConsCost",
        "Construction cost (equity-funded, total)",
        0,
        EUR,
        "EUR",
        "0 in the brief: the site is sold with planning, not built.",
    ),
    ("ConsStart", "Construction: first month", 1, INT, "month", ""),
    ("ConsMonths", "Construction: number of months", 0, INT, "months", ""),
    ("SellCost", "Selling costs (share of sale price)", 0.0, PCT, "", ""),
    ("#", "Planning outcome scenarios", None, "", "", ""),
    (
        "ProbApproval",
        "Chance of approval",
        0.55,
        PCT,
        "",
        "Illustrative. Later supplied by the approval model.",
    ),
    ("SaleApproval", "Sale price if approved", 15_000_000, EUR, "EUR", "Illustrative."),
    ("SaleRefusal", "Sale price if refused", 7_500_000, EUR, "EUR", "Illustrative."),
    (
        "DelayMonths",
        "Delay case: approval arrives this many months late",
        12,
        INT,
        "months",
        "Scenario C: approved, but the sale happens DelayMonths later. Not in the weighting.",
    ),
    ("#", "LP/GP waterfall (European)", None, "", "", ""),
    ("WFScenario", "Waterfall shows scenario (1 = approval, 2 = refusal)", 1, INT, "switch", ""),
    ("GPCommit", "GP share of equity (co-invest)", 0.10, PCT, "", "Common market term."),
    ("PrefRate", "Preferred return (annual, compounding)", 0.08, PCT, "", "Common market term."),
    ("CatchUp", "GP catch-up share", 1.0, PCT, "", "100% = full catch-up."),
    ("Carry", "Carried interest (GP promote)", 0.20, PCT, "", "Common market term."),
    ("#", "Reverse underwriting", None, "", "", ""),
    ("TargetIRR", "Target probability-weighted IRR", 0.15, PCT, "", ""),
    (
        "ScaleCosts",
        "Acquisition costs move with price? (1 = yes, 0 = fixed)",
        0,
        INT,
        "switch",
        "0 matches the brief (costs fixed at EUR 0.5m).",
    ),
    ("GridStart", "Price grid: first price", 6_500_000, EUR, "EUR", ""),
    ("GridStep", "Price grid: step", 125_000, EUR, "EUR", ""),
]

DERIVED: list[tuple[str, str, str, str]] = [
    ("Debt", "Loan amount", "=Price*LoanToValue", EUR),
    ("RateMonthly", "Interest rate per month", "=RateAnnual/12", "0.0000%"),
    (
        "SpendPerMonth",
        "Planning spend per month",
        "=IF(SpendEnd>=SpendStart,PlanSpend/(SpendEnd-SpendStart+1),0)",
        EUR,
    ),
    (
        "ConsPerMonth",
        "Construction spend per month",
        "=IF(ConsMonths>0,ConsCost/ConsMonths,0)",
        EUR,
    ),
    ("ProbRefusal", "Chance of refusal", "=1-ProbApproval", PCT),
    (
        "ExpectedSale",
        "Probability-weighted sale price",
        "=ProbApproval*SaleApproval+ProbRefusal*SaleRefusal",
        EUR,
    ),
    ("PrefMonthly", "Preferred return per month", "=(1+PrefRate)^(1/12)-1", "0.0000%"),
    ("CostShare", "Acquisition costs as share of price", "=IF(Price>0,AcqCosts/Price,0)", PCT),
    (
        "LTC",
        "Loan to cost (loan / all costs)",
        "=IF(Price+AcqCosts+PlanSpend+ConsCost>0,Debt/(Price+AcqCosts+PlanSpend+ConsCost),0)",
        PCT,
    ),
    ("HoldDelayed", "Sale month in the delay case", "=Hold+DelayMonths", INT),
]

INPUT_CELLS: dict[str, str] = {}


def build_inputs(wb: Workbook) -> None:
    ws = wb.create_sheet("Inputs")
    ws["B2"] = "Inputs"
    ws["B2"].font = TITLE
    ws["B3"] = "Edit only the yellow cells with blue text. Everything else is a formula."
    ws["B3"].font = Font(name=FONT, italic=False, color="595959")
    row = 5
    for key, label, value, fmt, unit, note in INPUTS:
        if key == "#":
            ws.cell(row, 2, label).font = BOLD
            for c in range(2, 5):
                ws.cell(row, c).fill = SECTION_FILL
            row += 1
            continue
        ws.cell(row, 2, label).font = BLACK
        cell = ws.cell(row, 3, value)
        cell.font = BLUE
        cell.fill = INPUT_FILL
        cell.number_format = fmt
        ws.cell(row, 4, unit).font = Font(name=FONT, color="595959")
        if note:
            cell.comment = Comment(note, "Planning Alpha")
        name(wb, key, "Inputs", f"$C${row}")
        INPUT_CELLS[key] = f"C{row}"
        row += 1
    row += 1
    ws.cell(row, 2, "Derived (formulas)").font = BOLD
    for c in range(2, 5):
        ws.cell(row, c).fill = SECTION_FILL
    row += 1
    for key, label, formula, fmt in DERIVED:
        ws.cell(row, 2, label).font = BLACK
        cell = ws.cell(row, 3, formula)
        cell.font = BLACK
        cell.number_format = fmt
        name(wb, key, "Inputs", f"$C${row}")
        INPUT_CELLS[key] = f"C{row}"
        row += 1
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 58
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 10


# --------------------------------------------------------------------------- Cash flows
CF_ROWS: dict[str, int] = {}
# Month 0 has no previous month: these rows start from a fixed formula instead.
CF_MONTH0 = {
    "debt_open": "=0",
    "a_cum": "={c}{a_cf}",
    "b_cum": "={c}{b_cf}",
    "d_debt_open": "=0",
    "d_cum": "={c}{d_cf}",
}


def build_cash_flows(wb: Workbook) -> None:
    ws = wb.create_sheet("Cash Flows")
    ws["A1"] = "Monthly deal cash flows (EUR)"
    ws["A1"].font = TITLE
    ws["A2"] = (
        "Months run across. Every row uses the same formula in every month. "
        "Columns after the sale month are zero."
    )
    ws["A2"].font = Font(name=FONT, color="595959")

    layout: list[tuple[str, str, str | None, str]] = [
        # key, label, formula template ({c}=this col, {p}=previous col), number format
        ("month", "Month", None, INT),
        ("year", "Year", "={c}{month}/12", "0.00"),
        ("date", "Date", "=EDATE(StartDate,{c}{month})", MONTH_FMT),
        ("active", "In hold (1/0)", "=IF({c}{month}<=Hold,1,0)", INT),
        ("exit", "Sale month (1/0)", "=IF({c}{month}=Hold,1,0)", INT),
        (
            "spendflag",
            "Planning spend month (1/0)",
            "=IF(AND({c}{month}>=SpendStart,{c}{month}<=SpendEnd,{c}{month}<=Hold),1,0)",
            INT,
        ),
        (
            "consflag",
            "Construction month (1/0)",
            "=IF(AND(ConsMonths>0,{c}{month}>=ConsStart,{c}{month}<ConsStart+ConsMonths,"
            "{c}{month}<=Hold),1,0)",
            INT,
        ),
        ("#", "Debt", None, ""),
        ("debt_open", "Loan at start of month", "={p}{debt_close}", EUR),
        ("debt_draw", "Loan drawn", "=IF({c}{month}=0,Debt,0)", EUR),
        ("interest", "Interest charged", "={c}{debt_open}*RateMonthly*{c}{active}", EUR),
        ("interest_rolled", "Interest added to loan", "=IF(InterestPaid=1,0,{c}{interest})", EUR),
        ("interest_paid", "Interest paid in cash", "={c}{interest}-{c}{interest_rolled}", EUR),
        (
            "debt_repay",
            "Loan repaid",
            "=IF({c}{exit}=1,{c}{debt_open}+{c}{debt_draw}+{c}{interest_rolled},0)",
            EUR,
        ),
        (
            "debt_close",
            "Loan at end of month",
            "={c}{debt_open}+{c}{debt_draw}+{c}{interest_rolled}-{c}{debt_repay}",
            EUR,
        ),
        ("#", "Uses of cash", None, ""),
        ("acq", "Purchase price and costs", "=IF({c}{month}=0,Price+AcqCosts,0)", EUR),
        ("u_interest", "Interest paid", "={c}{interest_paid}", EUR),
        ("u_plan", "Planning spend", "=SpendPerMonth*{c}{spendflag}", EUR),
        ("u_cons", "Construction", "=ConsPerMonth*{c}{consflag}", EUR),
        ("u_repay", "Loan repaid", "={c}{debt_repay}", EUR),
        ("uses", "Total uses", "=SUM({c}{acq}:{c}{u_repay})", EUR),
        ("#", "Scenario A: planning approved", None, ""),
        (
            "a_sale",
            "Sale proceeds (net of selling costs)",
            "={c}{exit}*SaleApproval*(1-SellCost)",
            EUR,
        ),
        ("a_src", "Loan drawn plus sale proceeds", "={c}{debt_draw}+{c}{a_sale}", EUR),
        ("a_in", "Equity in", "=MAX({c}{uses}-{c}{a_src},0)", EUR),
        ("a_out", "Equity out", "=MAX({c}{a_src}-{c}{uses},0)", EUR),
        ("a_cf", "Equity cash flow", "={c}{a_out}-{c}{a_in}", EUR),
        ("a_cum", "Cumulative equity cash flow", "={p}{a_cum}+{c}{a_cf}", EUR),
        (
            "a_ucf",
            "Unlevered cash flow (no loan)",
            "={c}{a_sale}-{c}{acq}-{c}{u_plan}-{c}{u_cons}",
            EUR,
        ),
        ("#", "Scenario B: planning refused", None, ""),
        (
            "b_sale",
            "Sale proceeds (net of selling costs)",
            "={c}{exit}*SaleRefusal*(1-SellCost)",
            EUR,
        ),
        ("b_src", "Loan drawn plus sale proceeds", "={c}{debt_draw}+{c}{b_sale}", EUR),
        ("b_in", "Equity in", "=MAX({c}{uses}-{c}{b_src},0)", EUR),
        ("b_out", "Equity out", "=MAX({c}{b_src}-{c}{uses},0)", EUR),
        ("b_cf", "Equity cash flow", "={c}{b_out}-{c}{b_in}", EUR),
        ("b_cum", "Cumulative equity cash flow", "={p}{b_cum}+{c}{b_cf}", EUR),
        (
            "b_ucf",
            "Unlevered cash flow (no loan)",
            "={c}{b_sale}-{c}{acq}-{c}{u_plan}-{c}{u_cons}",
            EUR,
        ),
        ("#", "Scenario C: approved after a delay (not in the weighting)", None, ""),
        ("d_active", "In hold (1/0)", "=IF({c}{month}<=HoldDelayed,1,0)", INT),
        ("d_exit", "Sale month (1/0)", "=IF({c}{month}=HoldDelayed,1,0)", INT),
        ("d_debt_open", "Loan at start of month", "={p}{d_debt_close}", EUR),
        ("d_interest", "Interest charged", "={c}{d_debt_open}*RateMonthly*{c}{d_active}", EUR),
        ("d_rolled", "Interest added to loan", "=IF(InterestPaid=1,0,{c}{d_interest})", EUR),
        ("d_paid", "Interest paid in cash", "={c}{d_interest}-{c}{d_rolled}", EUR),
        (
            "d_repay",
            "Loan repaid",
            "=IF({c}{d_exit}=1,{c}{d_debt_open}+{c}{debt_draw}+{c}{d_rolled},0)",
            EUR,
        ),
        (
            "d_debt_close",
            "Loan at end of month",
            "={c}{d_debt_open}+{c}{debt_draw}+{c}{d_rolled}-{c}{d_repay}",
            EUR,
        ),
        ("d_uses", "Total uses", "={c}{acq}+{c}{d_paid}+{c}{u_plan}+{c}{u_cons}+{c}{d_repay}", EUR),
        (
            "d_sale",
            "Sale proceeds (net of selling costs)",
            "={c}{d_exit}*SaleApproval*(1-SellCost)",
            EUR,
        ),
        ("d_src", "Loan drawn plus sale proceeds", "={c}{debt_draw}+{c}{d_sale}", EUR),
        ("d_in", "Equity in", "=MAX({c}{d_uses}-{c}{d_src},0)", EUR),
        ("d_out", "Equity out", "=MAX({c}{d_src}-{c}{d_uses},0)", EUR),
        ("d_cf", "Equity cash flow", "={c}{d_out}-{c}{d_in}", EUR),
        ("d_cum", "Cumulative equity cash flow", "={p}{d_cum}+{c}{d_cf}", EUR),
        (
            "d_ucf",
            "Unlevered cash flow (no loan)",
            "={c}{d_sale}-{c}{acq}-{c}{u_plan}-{c}{u_cons}",
            EUR,
        ),
        ("#", "Probability-weighted", None, ""),
        ("e_cf", "Expected equity cash flow", "=ProbApproval*{c}{a_cf}+ProbRefusal*{c}{b_cf}", EUR),
        (
            "e_ucf",
            "Expected unlevered cash flow",
            "=ProbApproval*{c}{a_ucf}+ProbRefusal*{c}{b_ucf}",
            EUR,
        ),
    ]
    row = 4
    for key, *_ in layout:
        if key != "#":
            CF_ROWS[key] = row
        row += 1

    header_row = 3
    ws.cell(header_row, 1, "EUR").font = HEAD
    ws.cell(header_row, 2, "Total").font = HEAD
    for i in range(MONTHS + 1):
        ws.cell(header_row, FIRST_COL + i, f"M{i}").font = HEAD
    for c in range(1, LAST_COL + 1):
        ws.cell(header_row, c).fill = HEAD_FILL
        ws.cell(header_row, c).alignment = Alignment(horizontal="center")

    totals = {
        "interest",
        "interest_paid",
        "debt_repay",
        "acq",
        "u_interest",
        "u_plan",
        "u_cons",
        "u_repay",
        "uses",
        "a_sale",
        "a_in",
        "a_out",
        "a_cf",
        "b_sale",
        "b_in",
        "b_out",
        "b_cf",
        "e_cf",
        "debt_draw",
        "interest_rolled",
        "a_ucf",
        "b_ucf",
        "d_interest",
        "d_paid",
        "d_repay",
        "d_uses",
        "d_sale",
        "d_in",
        "d_out",
        "d_cf",
        "d_ucf",
        "e_ucf",
    }
    row = 4
    for key, label, template, fmt in layout:
        if key == "#":
            ws.cell(row, 1, label).font = BOLD
            for c in range(1, LAST_COL + 1):
                ws.cell(row, c).fill = SECTION_FILL
            row += 1
            continue
        ws.cell(row, 1, label).font = (
            BOLD if key in {"uses", "a_cf", "b_cf", "d_cf", "e_cf"} else BLACK
        )
        if key in totals:
            t = ws.cell(row, 2, f"=SUM({rng(row)})")
            t.number_format = fmt
            t.font = BOLD
        for i in range(MONTHS + 1):
            c = FIRST_COL + i
            cell = ws.cell(row, c)
            if key == "month":
                cell.value = 0 if i == 0 else f"={col(c - 1)}{row}+1"
                if i == 0:
                    cell.font = BLUE
            else:
                assert template is not None
                use = CF_MONTH0[key] if i == 0 and key in CF_MONTH0 else template
                cell.value = use.format(c=col(c), p=col(c - 1), **CF_ROWS)
            cell.number_format = fmt
        if key in {"uses", "a_cf", "b_cf", "d_cf", "e_cf"}:
            for c in range(1, LAST_COL + 1):
                ws.cell(row, c).border = TOP_BORDER
        row += 1

    ws.freeze_panes = ws.cell(4, FIRST_COL)
    ws.column_dimensions["A"].width = 40
    ws.column_dimensions["B"].width = 15
    for i in range(MONTHS + 1):
        ws.column_dimensions[col(FIRST_COL + i)].width = 12


# --------------------------------------------------------------------------- Returns
RET_CELLS: dict[str, tuple[str, str]] = {}


def build_returns(wb: Workbook) -> None:
    ws = wb.create_sheet("Returns")
    cf = "Cash Flows"
    r = CF_ROWS
    dates = rng(r["date"], cf)
    ws["B2"] = "Returns by planning outcome"
    ws["B2"].font = TITLE
    headers = [
        "Case",
        "Chance",
        "Equity in (EUR)",
        "Equity back (EUR)",
        "Profit (EUR)",
        "Multiple",
        "IRR (monthly)",
        "IRR (annual)",
        "XIRR (dated)",
        "Unlevered IRR (annual)",
        "Peak equity (EUR)",
    ]
    for j, h in enumerate(headers):
        c = ws.cell(4, 2 + j, h)
        c.font = HEAD
        c.fill = HEAD_FILL
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    cases = [
        # key, label, chance, in, out, flows, unlevered flows, peak, fallback guess
        (
            "A",
            "Planning approved",
            "=ProbApproval",
            f"=SUM({rng(r['a_in'], cf)})",
            f"=SUM({rng(r['a_out'], cf)})",
            rng(r["a_cf"], cf),
            rng(r["a_ucf"], cf),
            f"=-MIN(0,MIN({rng(r['a_cum'], cf)}))",
            "0.02",
        ),
        (
            "B",
            "Planning refused",
            "=ProbRefusal",
            f"=SUM({rng(r['b_in'], cf)})",
            f"=SUM({rng(r['b_out'], cf)})",
            rng(r["b_cf"], cf),
            rng(r["b_ucf"], cf),
            f"=-MIN(0,MIN({rng(r['b_cum'], cf)}))",
            "-0.02",
        ),
        (
            "D",
            "Approved after delay",
            '="not weighted"',
            f"=SUM({rng(r['d_in'], cf)})",
            f"=SUM({rng(r['d_out'], cf)})",
            rng(r["d_cf"], cf),
            rng(r["d_ucf"], cf),
            f"=-MIN(0,MIN({rng(r['d_cum'], cf)}))",
            "0.01",
        ),
        (
            "E",
            "Probability-weighted (A and B)",
            "=ProbApproval+ProbRefusal",
            f'=-SUMIF({rng(r["e_cf"], cf)},"<0")',
            f'=SUMIF({rng(r["e_cf"], cf)},">0")',
            rng(r["e_cf"], cf),
            rng(r["e_ucf"], cf),
            None,
            "0.01",
        ),
    ]
    for i, (key, label, prob, e_in, e_out, flows, uflows, peak, guess) in enumerate(cases):
        row = 5 + i
        hold = "HoldDelayed" if key == "D" else "Hold"
        ws.cell(row, 2, label)
        chance = ws.cell(row, 3, prob)
        chance.number_format = PCT
        chance.alignment = Alignment(horizontal="right")
        ws.cell(row, 4, e_in).number_format = EUR
        ws.cell(row, 5, e_out).number_format = EUR
        ws.cell(row, 6, f"=E{row}-D{row}").number_format = EUR
        ws.cell(row, 7, f"=IF(D{row}>0,E{row}/D{row},0)").number_format = MULT
        # Guess from the multiple, so very negative IRRs still converge.
        guess_f = f"IF(AND(D{row}>0,E{row}>0),(E{row}/D{row})^(1/{hold})-1,{guess})"
        ws.cell(row, 8, f"=IRR({flows},{guess_f})").number_format = "0.000%"
        ws.cell(row, 9, f"=(1+H{row})^12-1").number_format = PCT
        ws.cell(row, 10, f"=XIRR({flows},{dates},I{row})").number_format = PCT
        ws.cell(row, 11, f"=(1+IRR({uflows},0.01))^12-1").number_format = PCT
        if peak:
            ws.cell(row, 12, peak).number_format = EUR
        cols = {
            "in": 4,
            "out": 5,
            "profit": 6,
            "multiple": 7,
            "irr_m": 8,
            "irr_a": 9,
            "xirr": 10,
            "unlev": 11,
            "peak": 12,
        }
        for k, idx in cols.items():
            if k == "peak" and not peak:
                continue
            RET_CELLS[f"{key}_{k}"] = ("Returns", f"{col(idx)}{row}")
        for c in range(2, 13):
            ws.cell(row, c).font = Font(name=FONT, bold=key == "E")
    ws["B10"] = "Chance of losing equity"
    ws["C10"] = "=IF(F5<0,ProbApproval,0)+IF(F6<0,ProbRefusal,0)"
    ws["C10"].number_format = PCT
    RET_CELLS["chance_of_loss"] = ("Returns", "C10")
    ws["B11"] = "Loan to cost"
    ws["C11"] = "=LTC"
    ws["C11"].number_format = PCT
    ws["B12"] = "Cost of a planning delay (IRR points, approved case)"
    ws["C12"] = "=I7-I5"
    ws["C12"].number_format = PCT
    notes = [
        "Probability-weighted IRR is the IRR of the weighted cash flows, not an average of IRRs.",
        "IRR (annual) compounds the monthly IRR; XIRR uses real dates from StartDate (ACT/365).",
        "Unlevered IRR ignores the loan: it shows the return on the site itself.",
    ]
    for n, text in enumerate(notes):
        ws.cell(14 + n, 2, text).font = Font(name=FONT, color="595959")
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 30
    for c in "CDEFGHIJKL":
        ws.column_dimensions[c].width = 15
    ws.row_dimensions[4].height = 32


# --------------------------------------------------------------------------- Reverse underwriting
def build_reverse(wb: Workbook) -> None:
    ws = wb.create_sheet("Reverse Underwriting")
    cf = "Cash Flows"
    r = CF_ROWS
    ws["B2"] = "Maximum price for the target return"
    ws["B2"].font = TITLE
    ws["B3"] = (
        "Each row re-runs the probability-weighted cash flows at one price. Debt moves "
        "with price; costs move too if ScaleCosts = 1."
    )
    ws["B3"].font = Font(name=FONT, color="595959")
    ws["B5"] = "Target IRR"
    ws["C5"] = "=TargetIRR"
    ws["C5"].number_format = PCT
    ws["B6"] = "Maximum price (interpolated between grid rows)"
    ws["B6"].font = BOLD
    ws["B7"] = "Rows that meet the target"
    first, last = 10, 10 + GRID_ROWS - 1
    ws["C7"] = f"=SUM(E{first}:E{last})"
    ws["C6"] = (
        f'=IF(C7=0,"Below grid",IF(C7={GRID_ROWS},"Above grid",'
        f"INDEX(B{first}:B{last},C7)+(INDEX(D{first}:D{last},C7)-TargetIRR)"
        f"/(INDEX(D{first}:D{last},C7)-INDEX(D{first}:D{last},C7+1))"
        f"*(INDEX(B{first}:B{last},C7+1)-INDEX(B{first}:B{last},C7))))"
    )
    ws["C6"].number_format = EUR
    ws["C6"].font = BOLD
    RET_CELLS["max_price"] = ("Reverse Underwriting", "C6")

    heads = ["Price (EUR)", "IRR (monthly)", "IRR (annual)", "Meets target"]
    for j, h in enumerate(heads):
        c = ws.cell(9, 2 + j, h)
        c.font = HEAD
        c.fill = HEAD_FILL
    flow_first = 7  # column G holds month 0 of each row's flows
    for i in range(MONTHS + 1):
        c = ws.cell(9, flow_first + i, f"M{i}")
        c.font = HEAD
        c.fill = HEAD_FILL
    for k in range(GRID_ROWS):
        row = first + k
        ws.cell(row, 2, "=GridStart" if k == 0 else f"=B{row - 1}+GridStep").number_format = EUR
        g_first, g_last = col(flow_first), col(flow_first + MONTHS)
        guess = "0.01" if k == 0 else f"C{row - 1}"
        ws.cell(row, 3, f"=IRR({g_first}{row}:{g_last}{row},{guess})").number_format = "0.000%"
        ws.cell(row, 4, f"=(1+C{row})^12-1").number_format = PCT
        ws.cell(row, 5, f"=IF(D{row}>=TargetIRR,1,0)").number_format = INT
        for i in range(MONTHS + 1):
            cc = col(FIRST_COL + i)  # matching column on Cash Flows
            m = f"'{cf}'!{cc}${r['month']}"
            act = f"'{cf}'!{cc}${r['active']}"
            ext = f"'{cf}'!{cc}${r['exit']}"
            plan = f"'{cf}'!{cc}${r['u_plan']}"
            cons = f"'{cf}'!{cc}${r['u_cons']}"
            p = f"$B{row}"
            costs = f"IF(ScaleCosts=1,{p}*CostShare,AcqCosts)"
            debt = f"{p}*LoanToValue"
            interest = f"IF(InterestPaid=1,{debt}*RateMonthly*{act}*({m}>0),0)"
            repay = f"IF(InterestPaid=1,{debt},{debt}*(1+RateMonthly)^Hold)"
            formula = (
                f"=IF({m}=0,{debt}-{p}-{costs},0)-{interest}-{plan}-{cons}"
                f"+{ext}*(ExpectedSale*(1-SellCost)-{repay})"
            )
            ws.cell(row, flow_first + i, formula).number_format = EUR
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 44
    for c in "CDE":
        ws.column_dimensions[c].width = 14
    for i in range(MONTHS + 1):
        ws.column_dimensions[col(flow_first + i)].width = 12
    ws.freeze_panes = "G10"


# --------------------------------------------------------------------------- Waterfall
WF_ROWS: dict[str, int] = {}
WF_MONTH0 = {
    "cap_open": "=0",
    "pref_open": "=0",
    "pref_accr": "=0",
    "cum_pref": "={c}{pref_paid}",
    "catch_up": "=IF(Carry>0,MIN({c}{cash2},MAX({c}{cu_target},0)),0)",
    "cum_cu": "={c}{catch_up}",
}


def build_waterfall(wb: Workbook) -> None:
    ws = wb.create_sheet("Waterfall")
    cf = "Cash Flows"
    r = CF_ROWS
    ws["A1"] = "European LP/GP waterfall, month by month (EUR)"
    ws["A1"].font = TITLE
    ws["A2"] = (
        "Order: return of capital, 8% pref (compounding), GP catch-up, then 80/20 split. "
        "Scenario set by WFScenario on Inputs."
    )
    ws["A2"].font = Font(name=FONT, color="595959")
    layout: list[tuple[str, str, str]] = [
        (
            "contrib",
            "Equity contributed",
            f"=IF(WFScenario=1,'{cf}'!{{c}}{r['a_in']},'{cf}'!{{c}}{r['b_in']})",
        ),
        (
            "dist",
            "Cash to distribute",
            f"=IF(WFScenario=1,'{cf}'!{{c}}{r['a_out']},'{cf}'!{{c}}{r['b_out']})",
        ),
        ("cap_open", "Unreturned capital at start", "={p}{cap_close}"),
        ("pref_open", "Unpaid pref at start", "={p}{pref_close}"),
        ("pref_accr", "Pref accrued this month", "=({c}{cap_open}+{c}{pref_open})*PrefMonthly"),
        ("cap_avail", "Capital after contributions", "={c}{cap_open}+{c}{contrib}"),
        ("roc", "Tier 1: return of capital", "=MIN({c}{dist},{c}{cap_avail})"),
        ("cap_close", "Unreturned capital at end", "={c}{cap_avail}-{c}{roc}"),
        ("cash1", "Cash left after tier 1", "={c}{dist}-{c}{roc}"),
        ("pref_due", "Pref due", "={c}{pref_open}+{c}{pref_accr}"),
        ("pref_paid", "Tier 2: preferred return", "=MIN({c}{cash1},{c}{pref_due})"),
        ("pref_close", "Unpaid pref at end", "={c}{pref_due}-{c}{pref_paid}"),
        ("cash2", "Cash left after tier 2", "={c}{cash1}-{c}{pref_paid}"),
        ("cum_pref", "Pref paid to date", "={p}{cum_pref}+{c}{pref_paid}"),
        (
            "cu_target",
            "Catch-up needed to date",
            "=IF(Carry>0,Carry*{c}{cum_pref}/(CatchUp-Carry),0)",
        ),
        (
            "catch_up",
            "Tier 3: GP catch-up",
            "=IF(Carry>0,MIN({c}{cash2},MAX({c}{cu_target}-{p}{cum_cu},0)),0)",
        ),
        ("cum_cu", "Catch-up paid to date", "={p}{cum_cu}+{c}{catch_up}"),
        ("cash3", "Cash left for the split", "={c}{cash2}-{c}{catch_up}"),
        ("promote", "Tier 4: GP promote (carry share)", "=Carry*{c}{cash3}"),
        ("inv_split", "Tier 4: investors' share", "={c}{cash3}-{c}{promote}"),
        (
            "lp_dist",
            "Paid to LP",
            "=(1-GPCommit)*({c}{roc}+{c}{pref_paid}+{c}{inv_split}+(1-CatchUp)*{c}{catch_up})",
        ),
        ("gp_dist", "Paid to GP (co-invest + promote)", "={c}{dist}-{c}{lp_dist}"),
        ("lp_cf", "LP net cash flow", "={c}{lp_dist}-(1-GPCommit)*{c}{contrib}"),
        ("gp_cf", "GP net cash flow", "={c}{gp_dist}-GPCommit*{c}{contrib}"),
    ]
    row = 5
    for key, *_ in layout:
        WF_ROWS[key] = row
        row += 1
    for c in range(1, LAST_COL + 1):
        ws.cell(4, c).fill = HEAD_FILL
    ws.cell(4, 1, "EUR").font = HEAD
    ws.cell(4, 2, "Total").font = HEAD
    for i in range(MONTHS + 1):
        ws.cell(4, FIRST_COL + i, f"M{i}").font = HEAD
    flow_rows = {
        "contrib",
        "dist",
        "roc",
        "pref_paid",
        "catch_up",
        "promote",
        "inv_split",
        "lp_dist",
        "gp_dist",
        "lp_cf",
        "gp_cf",
        "pref_accr",
    }
    for key, label, template in layout:
        row = WF_ROWS[key]
        ws.cell(row, 1, label).font = BOLD if key.startswith(("lp_", "gp_")) else BLACK
        if key in flow_rows:
            t = ws.cell(row, 2, f"=SUM({rng(row)})")
            t.number_format = EUR
            t.font = BOLD
        for i in range(MONTHS + 1):
            c = FIRST_COL + i
            cc = col(c)
            use = WF_MONTH0[key] if i == 0 and key in WF_MONTH0 else template
            formula = use.format(c=cc, p=col(c - 1), **WF_ROWS)
            cell = ws.cell(row, c, formula)
            cell.number_format = EUR
    summary = WF_ROWS["gp_cf"] + 2
    ws.cell(summary, 1, "Summary").font = BOLD
    lines = [
        (
            "LP multiple",
            f"=IF(SUM({rng(WF_ROWS['contrib'])})>0,SUM({rng(WF_ROWS['lp_dist'])})"
            f"/((1-GPCommit)*SUM({rng(WF_ROWS['contrib'])})),0)",
            MULT,
            "lp_multiple",
        ),
        (
            "LP IRR (annual)",
            f"=(1+IRR({rng(WF_ROWS['lp_cf'])},"
            f"IF(B{summary + 1}>0,B{summary + 1}^(1/Hold)-1,-0.05)))^12-1",
            PCT,
            "lp_irr",
        ),
        (
            "GP promote (catch-up + carry)",
            f"=CatchUp*SUM({rng(WF_ROWS['catch_up'])})+SUM({rng(WF_ROWS['promote'])})",
            EUR,
            "gp_promote",
        ),
        (
            "GP promote as share of total profit",
            f"=IF(SUM({rng(WF_ROWS['dist'])})>SUM({rng(WF_ROWS['contrib'])}),"
            f"B{summary + 3}/(SUM({rng(WF_ROWS['dist'])})-SUM({rng(WF_ROWS['contrib'])})),0)",
            PCT,
            "promote_share",
        ),
    ]
    for k, (label, formula, fmt, key) in enumerate(lines):
        rr = summary + 1 + k
        ws.cell(rr, 1, label)
        cell = ws.cell(rr, 2, formula)
        cell.number_format = fmt
        cell.font = BOLD
        RET_CELLS[f"wf_{key}"] = ("Waterfall", f"B{rr}")
    ws.freeze_panes = ws.cell(5, FIRST_COL)
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 15
    for i in range(MONTHS + 1):
        ws.column_dimensions[col(FIRST_COL + i)].width = 12


# --------------------------------------------------------------------------- Checks
def build_checks(wb: Workbook) -> None:
    ws = wb.create_sheet("Checks")
    cf = "Cash Flows"
    r = CF_ROWS
    w = WF_ROWS
    ws["B2"] = "Model checks"
    ws["B2"].font = TITLE
    for j, h in enumerate(["Check", "Value", "Pass?"]):
        c = ws.cell(4, 2 + j, h)
        c.font = HEAD
        c.fill = HEAD_FILL

    def sp(a: str, b: str) -> str:
        return f"SUMPRODUCT(ABS({a}-({b})))"

    checks = [
        (
            "Approved: loan + sale + equity in = uses + equity out, every month (total gap)",
            "="
            + sp(
                f"{rng(r['a_src'], cf)}+{rng(r['a_in'], cf)}",
                f"{rng(r['uses'], cf)}+{rng(r['a_out'], cf)}",
            ),
            '=IF(C{row}<0.01,"PASS","FAIL")',
        ),
        (
            "Refused: loan + sale + equity in = uses + equity out, every month (total gap)",
            "="
            + sp(
                f"{rng(r['b_src'], cf)}+{rng(r['b_in'], cf)}",
                f"{rng(r['uses'], cf)}+{rng(r['b_out'], cf)}",
            ),
            '=IF(C{row}<0.01,"PASS","FAIL")',
        ),
        (
            "Delay case: loan + sale + equity in = uses + equity out (total gap)",
            "="
            + sp(
                f"{rng(r['d_src'], cf)}+{rng(r['d_in'], cf)}",
                f"{rng(r['d_uses'], cf)}+{rng(r['d_out'], cf)}",
            ),
            '=IF(C{row}<0.01,"PASS","FAIL")',
        ),
        (
            "Delay case: loan left after its sale month",
            f"=SUMPRODUCT({rng(r['d_debt_close'], cf)},{rng(r['d_exit'], cf)})",
            '=IF(ABS(C{row})<0.01,"PASS","FAIL")',
        ),
        (
            "Lowest loan balance (never below zero)",
            f"=MIN({rng(r['debt_close'], cf)})",
            '=IF(C{row}>=-0.01,"PASS","FAIL")',
        ),
        (
            "Loan left after the sale month",
            f"=SUMPRODUCT({rng(r['debt_close'], cf)},{rng(r['exit'], cf)})",
            '=IF(ABS(C{row})<0.01,"PASS","FAIL")',
        ),
        (
            "Waterfall: LP + GP = cash distributed (total gap)",
            "="
            + sp(
                f"{rng(w['lp_dist'], 'Waterfall')}+{rng(w['gp_dist'], 'Waterfall')}",
                rng(w["dist"], "Waterfall"),
            ),
            '=IF(C{row}<0.01,"PASS","FAIL")',
        ),
        (
            "Chances add up to 100%",
            "=ProbApproval+ProbRefusal",
            '=IF(AND(ProbApproval>=0,ProbApproval<=1,ABS(C{row}-1)<1E-9),"PASS","FAIL")',
        ),
        (
            "Hold, including the delay case, within the model's 60 months",
            "=HoldDelayed",
            f'=IF(AND(Hold>=1,DelayMonths>=0,HoldDelayed<={MONTHS}),"PASS","FAIL")',
        ),
        (
            "Planning spend ends by the sale month",
            "=SpendEnd",
            "=IF(OR(PlanSpend=0,AND(SpendStart>=1,SpendEnd>=SpendStart,SpendEnd<=Hold)),"
            '"PASS","FAIL")',
        ),
        ("Catch-up above carry", "=CatchUp-Carry", '=IF(OR(Carry=0,C{row}>0),"PASS","FAIL")'),
    ]
    row = 5
    for label, value, test in checks:
        ws.cell(row, 2, label)
        ws.cell(row, 3, value).number_format = "#,##0.00"
        ws.cell(row, 4, test.format(row=row)).alignment = Alignment(horizontal="center")
        row += 1
    ws.cell(row + 1, 2, "ALL CHECKS").font = BOLD
    ws.cell(row + 1, 4, f'=IF(COUNTIF(D5:D{row - 1},"PASS")={len(checks)},"ALL PASS","FIX")')
    ws.cell(row + 1, 4).font = BOLD
    ws.cell(row + 1, 4).fill = OK_FILL
    RET_CELLS["all_checks"] = ("Checks", f"D{row + 1}")
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 74
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 12


# --------------------------------------------------------------------------- Read me
def build_readme(wb: Workbook) -> None:
    ws = wb.active
    ws.title = "Read Me"
    lines = [
        ("Planning Alpha: deal engine (Phase 1)", TITLE),
        ("", None),
        ("What it does", BOLD),
        (
            "Prices a development site whose sale price depends on a planning decision. Two "
            "outcomes (approved / refused), monthly cash flows, debt, returns, a European LP/GP "
            "waterfall and the maximum price for a target return.",
            None,
        ),
        ("", None),
        ("How to use it", BOLD),
        ("1. Change only the yellow cells with blue text on the Inputs sheet.", None),
        ("2. Read results on Returns, Waterfall and Reverse Underwriting.", None),
        ("3. Check the Checks sheet says ALL PASS before trusting any number.", None),
        ("", None),
        ("Colour code", BOLD),
        (
            "Blue text on yellow: input you can change. Black text: formula. Never type over a "
            "formula.",
            None,
        ),
        ("", None),
        ("Sheets", BOLD),
        (
            "Inputs: every assumption, one per cell, each with a name used in formulas "
            "(e.g. =Price*LoanToValue).",
            None,
        ),
        (
            "Cash Flows: months 0-60 across; loan, uses of cash, and equity in/out per scenario.",
            None,
        ),
        (
            "Returns: equity in and back, multiple, IRR, XIRR, unlevered IRR, peak equity, and a "
            "delayed-approval case.",
            None,
        ),
        ("Reverse Underwriting: IRR at 21 prices and the interpolated maximum price.", None),
        ("Waterfall: return of capital, pref, catch-up and split, month by month.", None),
        ("Checks: sources equal uses every month, loan repaid, waterfall adds up.", None),
        ("", None),
        ("Important", BOLD),
        (
            "All numbers are illustrative, taken from the corrected brief (Dec 2026). They are not "
            "Irish transaction data and this is not investment advice.",
            None,
        ),
        (
            "The Python engine (planning_alpha.engine) reproduces this workbook to the euro; "
            "tests/engine/test_excel_tieout.py proves it on every run.",
            None,
        ),
    ]
    for i, (text, font) in enumerate(lines, start=2):
        c = ws.cell(i, 2, text)
        c.font = font or Font(name=FONT)
        c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions["B"].width = 110


def main() -> None:
    wb = Workbook()
    build_readme(wb)
    build_inputs(wb)
    build_cash_flows(wb)
    build_returns(wb)
    build_reverse(wb)
    build_waterfall(wb)
    build_checks(wb)
    # Named outputs, so tests and other tools never depend on cell positions.
    for key, (sheet, cell) in RET_CELLS.items():
        letters = "".join(ch for ch in cell if ch.isalpha())
        digits = "".join(ch for ch in cell if ch.isdigit())
        name(wb, f"Out_{key}", sheet, f"${letters}${digits}")
    for ws in wb.worksheets:
        style_all(ws)
        ws.sheet_view.showGridLines = False
    wb.save(OUT)
    print(f"Saved {OUT}")


if __name__ == "__main__":
    main()
