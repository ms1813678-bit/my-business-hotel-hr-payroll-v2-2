"""Payroll register (كشف الرواتب): one landscape A4 sheet set for a whole payroll run.

Layout is the owner's pick (modern design 1) in the cream/gold palette. Columns that are zero
for every employee are left out; a zero for a single employee shows as a light dash. Three
signature lines close the register: HR preparer, accounts reviewer, general manager approval.
"""
from __future__ import annotations

import math
from decimal import Decimal
from io import BytesIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.localized_names import item_department, item_employee_name
from app.models import PayrollItem, PayrollRun
from app.payroll_workflow import deduction_line_amount
from app.print_amounts import fmt_pounds, printed_pounds, printed_total, rounding_gap
from app.print_layout import TITLE_SEPARATOR as _TITLE_SEP
from app.report_builder import _AR_MONTHS, _L, _NumberedCanvas
from app.xlsx_safety import neutralize_formula_cells

CREAM = "#FAF8F4"
PAGE_BACKGROUND = "#FFFFFF"   # Mo, 4 Dec 2026 22:40: printed and exported pages are white, to save ink
GOLD = "#B79A5B"
GOLD_DARK = "#8A7340"
INK = "#1C2430"
LINE = "#E5DEC9"
SOFT = "#F3EDE0"
NAVY = "#2F4163"
MUTED = "#B6AE98"
HOTEL_NAME = "M.Y. Business Hotel"


_XLSX_BODY_PT = 11.0     # the size the workbook's body cells are written at
_XLSX_UNIT_PT = 5.25     # one Excel column-width unit is about 5.25 points at 96 dpi
_METRIC_FONT: str | None = None


def _metric_font() -> str:
    """The font the pages are drawn with, registered once, so widths come from real glyph advances."""
    global _METRIC_FONT
    if _METRIC_FONT is None:
        from pathlib import Path

        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        name = "RegisterMetric"
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(
                TTFont(name, str(Path(__file__).parent / "static/fonts/DroidSansFallbackFull.ttf"))
            )
        _METRIC_FONT = name
    return _METRIC_FONT


def _wrapped_lines(text: str, width_units: float) -> int:
    """How many lines the cell really wraps to at this column width, word by word, in the drawn font.

    The height used to come from the total width divided by the column width, which ignores where words break: the
    Arabic «خصم تأخير/انصراف مبكر» measured as two lines and took three, so «مبكر» was drawn outside its box (
    10 Dec 2026). A word wider than the column breaks inside the word, so it counts as more than one line.
    """
    from reportlab.pdfbase.pdfmetrics import stringWidth

    usable = max(width_units - 0.7, 1) * _XLSX_UNIT_PT
    font, size = _metric_font(), _XLSX_BODY_PT
    space = stringWidth(" ", font, size)
    lines, current = 1, 0.0
    for word in str(text).split():
        word_pt = stringWidth(word, font, size)
        if word_pt > usable:
            lines += math.ceil(word_pt / usable) - 1
            current = word_pt % usable
            continue
        if current and current + space + word_pt > usable:
            lines += 1
            current = word_pt
        else:
            current = current + (space if current else 0) + word_pt
    return lines


def _column_width(label: str, minimum: float = 14.0) -> float:
    """A column wide enough for the longest word of its own title, so a wrapped title never breaks inside a word."""
    widest = max((_cell_units(word) for word in str(label).split()), default=0.0)
    return max(minimum, round(widest + 1.0))


def _cell_units(text: str) -> float:
    """Column units a cell's text occupies, measured from the drawn font's real advance widths.

    Counting characters (Latin 1, Arabic 0.62, CJK 1.7) under-measured Arabic beside Latin: the English register's
    employee cell ran past its column and drew over itself, and the wrapped line the estimate never counted had no row
    height to sit in. stringWidth on the font the pages are drawn with replaces the estimate for every language.
    """
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return stringWidth(str(text), _metric_font(), _XLSX_BODY_PT) / _XLSX_UNIT_PT

# Register-only labels, authored in Arabic with their English and Chinese forms.
TEXT = {
    "title": ("كشف الرواتب", "Payroll Register", "工资总表"),
    "period": ("الفترة:", "Period:", "期间："),
    "pay_date": ("تاريخ الصرف:", "Pay date:", "发薪日期："),
    "count": ("عدد الموظفين", "Employees", "员工人数"),
    "total": ("الإجمالي", "Total", "合计"),
    "employee": ("الموظف", "Employee", "员工"),
    "net_total": ("صافي الرواتب", "Total net pay", "实发合计"),
    "sig_prepared": ("إعداد الموارد البشرية", "Prepared by HR", "人力资源编制"),
    "sig_reviewed": ("مراجعة الحسابات", "Accounts review", "财务审核"),
    "sig_approved": ("اعتماد المدير العام", "General manager approval", "总经理批准"),
    "note": (
        "الأعمدة التي قيمتها صفر لكل الموظفين لا تظهر، وتظهر شرطة خفيفة عند الصفر لموظف واحد.",
        "Columns that are zero for every employee are not shown; a single zero appears as a light dash.",
        "对所有员工均为零的栏目不显示；个别员工为零时显示浅色横线。",
    ),
    "carry_note": (
        "صافي المستحق = إجمالي المستحقات − إجمالي الخصومات + المرحَّل إلى الشهر التالي، وهو المبلغ المدفوع فعليًا.",
        "Net due = total earnings - total deductions + carried to next month, and it is the amount actually paid.",
        "应付净额 = 应发总额 − 扣款总额 + 结转至下月，即实际支付金额。",
    ),
    "currency": ("ج.م", "EGP", "埃及镑"),
    "allowance_gap": (
        "تنبيه: بدلات الشهر السابق لم تُسجَّل لهذا الشهر",
        "Note: last month's allowances are not recorded for this month",
        "提示：上月津贴未在本月记录",
    ),
}
_LANG_INDEX = {"ar": 0, "en": 1, "zh": 2}

# (key, authored label, getter) in print order.
EARNING_COLUMNS = (
    ("base", "الأساسي بعد التناسب", lambda i: i.base_salary),
    ("attendance", "مكافأة حضور", lambda i: i.attendance_bonus),
    ("performance", "مكافأة أداء", lambda i: i.performance_bonus),
    ("occupancy", "مكافأة إشغال", lambda i: i.occupancy_bonus),
    ("other_bonus", "مكافآت أخرى", lambda i: i.other_bonus),
    ("staff_reward", "مكافآت الإجراءات", lambda i: i.staff_reward_amount),
    ("overtime", "قيمة الوقت الإضافي", lambda i: i.overtime_amount),
    ("allowances", "البدلات", lambda i: _allowances(i)),
    # Its own named column, inside the earnings total: the cash-out is not salary but it is pay, added to the net in the
    # month it is approved (rules item 1, Mo's explicit approval 28 Nov 2026 16:32, wamid ...MEI0NTI0MzcA). It used to
    # sit outside the earnings group and outside the net, which printed a row whose own cells could not reach its net.
    ("leave_cash", "بدل رصيد الإجازات", lambda i: i.leave_cash_amount),
)
# The amount getters read the effective line (payroll_workflow.deduction_line_amount), so a cancelled line
# prints and totals at zero here exactly as it does on the payslip and in the net.
DEDUCTION_COLUMNS = (
    ("absence", "خصم الغياب", lambda i: deduction_line_amount(i, "absence_deduction")),
    ("lateness", "تأخير / انصراف", lambda i: deduction_line_amount(i, "lateness_deduction")),
    ("insurance", "حصة التأمين", lambda i: deduction_line_amount(i, "insurance_share")),
    ("taxes", "الضرائب", lambda i: deduction_line_amount(i, "taxes")),
    ("advance", "خصم السلف", lambda i: deduction_line_amount(i, "advance_deduction")),
    ("sanctions", "خصم الجزاءات", lambda i: deduction_line_amount(i, "staff_sanction_amount")),
    ("carried", "مرحّل من الشهر السابق", lambda i: deduction_line_amount(i, "carried_in_deduction")),
    ("other_ded", "خصومات أخرى", lambda i: deduction_line_amount(i, "other_deductions")),
)
# Empty since the cash-out became an earning column (rules item 1, 28 Nov 2026). The loops that print this group stay,
# so a future figure that belongs outside the earnings and the net has one place to be declared instead of six.
OUTSIDE_COLUMNS = ()


def _allowances(item) -> Decimal:
    from app.allowance_catalog import total as allowance_total

    return Decimal(str(allowance_total(item) or 0))


def _dec(value) -> Decimal:
    return Decimal(str(value or 0))


def _net_column(item) -> Decimal:
    """The net the row prints: the stored net_pay, the same figure the payslip prints and the payment is checked against.

    It used to print the net before the amount carried to the next month, so a carried row printed a figure that was
    neither stored nor paid (final-review choices:41 — the net prints the amount actually paid, 7 Dec 2026 11:30).
    The carry keeps its own column beside it, and what the month could not deduct is never inside the net.
    """
    return _dec(item.net_pay)


def _printed_earn(item, earn_cols) -> Decimal:
    """The row's earnings total as it prints: the sum of the printed earning cells, not the exact sum rounded once."""
    return sum((printed_pounds(_dec(c[2](item))) for c in earn_cols), Decimal(0))


def _printed_ded(item, ded_cols) -> Decimal:
    """The row's deductions total as it prints: the sum of the printed deduction cells."""
    return sum((printed_pounds(_dec(c[2](item))) for c in ded_cols), Decimal(0))


class PayrollRegisterNotReadable(ValueError):
    """The register refuses to print a row whose stored net disagrees with its own printed lines.

    A payroll sheet is signed by three people, so printing it while it does not add up is worse than refusing it
    The message is what the person reading the error page acts on.
    """

    def __init__(self, employees):
        self.employees = list(employees)
        # Formal Arabic, not the Egyptian colloquial it was written in (review of 9 Dec 2026, REG-C). The message is
        # written in Arabic because that is the source language every page translates from: `_friendly_error_page`
        # passes it through `translate_text`, so the English and Chinese error pages read it in their own language
        # (measured 11 Dec 2026; pinned by test_payroll_guards.test_the_register_refusal_reads_in_every_language).
        super().__init__("كشف الرواتب غير مطابق للأرقام المخزّنة للبنود. راجع البنود المذكورة قبل الطباعة. "
                         "لم يُطبع أي بند ولم يتغيّر أي شيء.")


def _gap_is_rounding_only(items, earn_cols, ded_cols) -> list:
    """The employees whose printed row cannot read across, so the sheet refuses instead of hiding it in a gap.

    Each printed money line can be off by half a pound, so a difference up to half the number of lines is whole-pound
    rounding. Anything larger is a disagreement between the stored net and the row's own lines, and the payslip already
    refuses to absorb it (app/payslip.py, Instinct 12:19); the register must not print it under the name "فرق التقريب"
    either, because a deduction that never reached the net would read as rounding (final-review choices:41 — the net prints the amount actually paid (7 Dec 2026 11:30)).
    """
    limit = Decimal(len(earn_cols) + len(ded_cols)) / 2
    return [(item.employee_name_snapshot or item.employee_code_snapshot) for item in items
            if abs(_rounding_gap(item, earn_cols, ded_cols)) > limit]


def _rounding_gap(item, earn_cols, ded_cols) -> Decimal:
    """The pounds whole-pound printing moves, so every row reads across: earnings - deductions + carried + gap = net.

    payroll rules:59 — totals equal the sum of the printed figures (5 Dec 2026 09:43; found by reviewer3): a row of 6,000.40 basic plus 100.30 attendance prints 6,000 and 100, so its
    earnings total prints 6,100, while the stored net it must show is 6,101. Without this column the net column stood
    a pound above the sum of its own row and the sheet could not be read across. The gap carries the rounding of every
    line plus the distance between the exact net and the stored net, and it prints only when a row needs it.

    The carried amount is part of the row's own arithmetic, not rounding: on a shortfall row the net is held at zero and
    the excess sits in the carried column, so subtracting it here leaves the gap at zero instead of printing the whole
    carry a second time beside it (reviewer 3, 8 Dec 2026; the payslip already refused to absorb a gap
    larger than half its lines, app/payslip.py).
    """
    return rounding_gap(_dec(item.net_pay), _printed_earn(item, earn_cols), _printed_ded(item, ded_cols),
                        _dec(item.carried_out_amount))


def _with_rounding_gap_line(items, earn_cols, ded_cols):
    """The rounding gap as a printed line inside the group it belongs to, the way the payslip prints it.

    The register used to keep the gap in a column of its own beside the two groups, so a month that printed 1,986 of
    deductions on the payslip printed 1,985 here with a -1 beside it, and the same month read two ways on two documents
    (review of 8 Dec 2026, item 8). The gap is now a row inside the deductions when the row is short and inside the
    earnings when it is long, so the printed lines still sum to the printed total, the sign matches the payslip, and the
    net does not move.
    """
    gaps = {item.id: _rounding_gap(item, earn_cols, ded_cols) for item in items}
    if any(gap < 0 for gap in gaps.values()):
        # Two gap columns can print at once, one under earnings and one under deductions, and both used to carry the
        # same title, so the finance reader could not tell which group a gap belonged to (independent review,
        # 14 Dec 2026). Naming only: no column, figure or order changes.
        ded_cols = ded_cols + [("rounding_gap", "تقريب خصم",
                                lambda item: max(Decimal(0), -gaps[item.id]))]
    if any(gap > 0 for gap in gaps.values()):
        earn_cols = earn_cols + [("rounding_gap", "تقريب مستحق",
                                  lambda item: max(Decimal(0), gaps[item.id]))]
    return earn_cols, ded_cols


def printed_totals(items) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """The register's totals: the sum of the printed cells, the way the panel above the table prints them.

    The carried amount comes back with them: a shortfall row holds its net at zero and puts the excess in the carried
    column, so earnings minus deductions is that much above the net, and a reader without the carry reads it as
    rounding (the run page's header printed 500 of "rounding difference" that was 500 carried, 12 Dec 2026).

    One implementation for the printed sheet and for the payroll run page: the page's header summed the stored
    figures with their piastres while the cards beside it printed whole pounds, so the same month read 6,733.33 in
    the header, 6,733 on the card and 6,155 in the register (11 Dec 2026). The rounding-gap column is part of the
    earnings or the deductions here exactly as it prints, so earnings minus deductions is the net to the pound.
    """
    earn_cols, ded_cols = register_columns(items)
    earn_cols, ded_cols = _with_rounding_gap_line(items, earn_cols, ded_cols)
    return (printed_total([_printed_earn(item, earn_cols) for item in items]),
            printed_total([_printed_ded(item, ded_cols) for item in items]),
            printed_total([_net_column(item) for item in items]),
            printed_total([_dec(item.carried_out_amount) for item in items]))


def _money(value: Decimal) -> str:
    """Printed money on the register: whole pounds (Mo, 6 Dec 2026, restated 7 Dec 2026).

    The register kept two decimals while every other printed sheet had already moved to whole pounds, so the same
    net appeared as 6,000.90 here and 6,002 on the payslip.
    """
    return fmt_pounds(value)


def _full_width(sheet, row, columns: int = 8) -> None:
    """One sentence across the sheet, wrapped, with the height its lines need.

    Written into column A alone a period line or a footnote printed only as far as that column's edge (
    7 Dec 2026: the register's period line and its zero-columns note were cut).
    """
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter

    from app.print_layout import display_width

    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=columns)
    cell = sheet.cell(row=row, column=1)
    cell.alignment = Alignment(wrap_text=True, vertical="top")
    span = sum((sheet.column_dimensions[get_column_letter(c)].width or 8.43) for c in range(1, columns + 1))
    text = str(cell.value or "")
    lines = max(1, -(-int(display_width(text)) // max(20, int(span))))
    sheet.row_dimensions[row].height = max(15, lines * 14)


def register_columns(items) -> tuple[list, list]:
    """Earning and deduction columns that are non-zero for at least one employee (base always shown)."""
    earnings = [c for c in EARNING_COLUMNS if c[0] == "base" or any(_dec(c[2](i)) != 0 for i in items)]
    deductions = [c for c in DEDUCTION_COLUMNS if any(_dec(c[2](i)) != 0 for i in items)]
    return earnings, deductions


def _paid_dates(db: Session, items) -> dict:
    """The date the money actually left, per item, read from the recorded payments.

    An unpaid row prints a dash instead of the run's planned pay date. A corrected payment is superseded by its
    replacement; only the row that still stands prints, so a correction dated in another month cannot print two pay
    dates (review of 8 Dec 2026, REG-6). Shared by the printed register and the workbook so the two cannot drift
    (review of 9 Dec 2026, REG-B).
    """
    from app.models import PayrollPayment
    paid = {}
    for item_id, paid_at in db.execute(
        select(PayrollPayment.payroll_item_id, PayrollPayment.paid_at).where(
            PayrollPayment.payroll_item_id.in_([i.id for i in items] or [-1]),
            PayrollPayment.superseded_by_payment_id.is_(None),
        ).order_by(PayrollPayment.paid_at)
    ).all():
        paid.setdefault(item_id, set()).add(paid_at.strftime("%d/%m/%Y"))
    return {item_id: "، ".join(sorted(dates)) for item_id, dates in paid.items()}


def build_payroll_register_pdf(db: Session, run: PayrollRun, generated_at, language: str = "ar") -> bytes:
    from app.reports import note_document_start

    note_document_start()
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        HRFlowable,
        KeepTogether,
        LongTable,
        SimpleDocTemplate,
        Spacer,
        TableStyle,
    )

    from app.print_layout import pdf_logo
    from app.reports import _cell_paragraph as Paragraph
    from app.reports import _pdf_cell, _pdf_font_name

    items = list(db.scalars(
        select(PayrollItem).where(PayrollItem.payroll_run_id == run.id).order_by(PayrollItem.employee_code_snapshot)
    ))
    idx = _LANG_INDEX.get(language, 0)
    # The columns are written in reading order for Arabic and reversed for drawing. English and Chinese read left to
    # right, so they draw the same list unreversed: the old sheet put the employee on the far right and the net on the
    # far left in an English PDF.
    rtl = language not in ("en", "zh")

    def T(key):
        return TEXT[key][idx]

    def L(text):
        return _L(text, language)

    arabic_font = _pdf_font_name()
    if language == "zh":
        from app.reports import _pdf_cell_cjk, _pdf_cjk_font_name
        font_name = _pdf_cjk_font_name()

        def cell_(value):
            return _pdf_cell_cjk(value, arabic_font, western=False)
    else:
        font_name = arabic_font
        cell_ = lambda value: _pdf_cell(value, western=False)  # payroll vocabulary: digits unchanged

    earn_cols, ded_cols = register_columns(items)
    earn_cols, ded_cols = _with_rounding_gap_line(items, earn_cols, ded_cols)
    # Variant A, the owner's pick (Mo, 7 Dec 2026): a column that is zero for every employee stays off
    # the page, the two structural totals included. The note that used to promise this went with the panel; the page
    # now shows it.
    has_ded = any(_dec(c[2](i)) != 0 for c in ded_cols for i in items)
    has_carry = any(_dec(i.carried_out_amount) != 0 for i in items)
    has_leave_cash = any(_dec(c[2](i)) != 0 for c in OUTSIDE_COLUMNS for i in items)
    # Measured on the columns before the gap line is added, so the gap never counts itself.
    base_earn, base_ded = register_columns(items)
    broken = _gap_is_rounding_only(items, base_earn, base_ded)
    if broken:
        raise PayrollRegisterNotReadable(broken)

    base = getSampleStyleSheet()["BodyText"]
    cell_style = ParagraphStyle("RGCell", parent=base, fontName=font_name, fontSize=8, leading=10.5, alignment=TA_CENTER, wordWrap=None)
    name_style = ParagraphStyle("RGName", parent=cell_style, alignment=TA_RIGHT if language not in ("en", "zh") else TA_LEFT)
    num_style = ParagraphStyle("RGNum", parent=cell_style, fontName=arabic_font)
    head_style = ParagraphStyle("RGHead", parent=cell_style, textColor=colors.white, fontSize=8, leading=10)
    sub_style = ParagraphStyle("RGSub", parent=cell_style, textColor=colors.HexColor(GOLD_DARK), fontSize=7.5, leading=9.5)
    title_style = ParagraphStyle("RGTitle", parent=cell_style, fontSize=20, leading=25, alignment=TA_RIGHT, textColor=colors.HexColor(INK))
    meta_style = ParagraphStyle("RGMeta", parent=cell_style, fontSize=9, leading=12, alignment=TA_RIGHT, textColor=colors.HexColor("#6B6350"))
    hotel_style = ParagraphStyle("RGHotel", parent=cell_style, fontName=arabic_font, fontSize=10, leading=13, alignment=TA_LEFT, textColor=colors.HexColor(INK))

    output = BytesIO()
    page = landscape(A4)
    document = SimpleDocTemplate(
        output, pagesize=page, rightMargin=12 * mm, leftMargin=12 * mm, topMargin=11 * mm, bottomMargin=14 * mm,
        title=f"{T('title')} {run.period_start.isoformat()}", author="M.Y. Business Hotel HR System",
    )
    width = page[0] - document.leftMargin - document.rightMargin

    month_text = L(f"{_AR_MONTHS[run.period_start.month - 1]} {run.period_start.year}")
    from app.print_amounts import period_range
    period = period_range(run.period_start, run.period_end)

    # The panel above the table prints the same figures as the total row beneath it: the sum of the printed lines,
    # so three printed 396s read 1,188 in both places instead of 1,188 below and 1,187 above (8 Dec 2026 decisions item 14 (PROJECT_DECISIONS_NOTEBOOK_AR.md) — the total is the sum of the printed cells).
    totals_earn, totals_ded, totals_net, _totals_carried = printed_totals(items)

    # Header: the hotel name and the title block beside the logo, one row (the logo used to sit
    # above the name here).
    logo = pdf_logo("LEFT", height_mm=13)
    head_cells = [
        logo[0] if logo else "",
        [
            Paragraph(cell_(HOTEL_NAME), hotel_style),
            Paragraph(cell_(f"{T('title')} · {month_text}"), title_style),
            Paragraph(cell_(f"{T('period')} {period} · {T('pay_date')} {run.pay_date.strftime('%d/%m/%Y')}"), meta_style),
        ],
    ]
    header = LongTable([head_cells], colWidths=[width * 0.11, width * 0.89])
    header.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story = [
        header,
        HRFlowable(width="100%", thickness=1.2, color=colors.HexColor(GOLD), spaceBefore=1, spaceAfter=2 * mm),
        Spacer(1, 3 * mm),
    ]

    # The four-figure summary panel above the table is gone: variant A, the owner's pick (Mo, 7 Dec 2026 through
    # Instinct). The total row beneath the table prints the same figures.

    # Instinct table. Build logical right-to-left columns, then reverse for drawing.
    columns = [("no", ""), ("who", T("employee"))]
    columns += [(c[0], L(c[1])) for c in earn_cols] + [("t_earn", L("إجمالي المستحقات"))]
    columns += [(c[0], L(c[1])) for c in ded_cols]
    if has_ded:
        columns += [("t_ded", L("إجمالي الخصومات"))]
    # Decision 10: what the month could not deduct. Its own column, never added to the deduction total.
    if has_carry:
        columns += [("carried_out", L("مرحَّل إلى الشهر التالي"))]
    columns += [("net", L("صافي المستحق"))]
    # Leave cash prints after the net, in its own column and outside both groups (Mo, 8 Dec 2026).
    if has_leave_cash:
        columns += [(c[0], L(c[1])) for c in OUTSIDE_COLUMNS]
    # The date the money actually left, the same column the workbook carries (the printed sheet must
    # not drop information the workbook has). The header is the short approved label «تاريخ الصرف», so it fits the
    # column; the workbook keeps the longer «تاريخ الصرف الفعلي».
    columns += [("paid", L("تاريخ الصرف"))]

    def rev(row):
        return list(reversed(row)) if rtl else list(row)

    n_cols = len(columns)
    paid_labels = _paid_dates(db, items)

    # Column widths are measured, not shared out evenly: with eleven columns and up, an equal share was about 10 mm,
    # narrower than a figure like 12,345.67 at 8pt, so a number broke across two lines and read as "12,34 / 5.67"
    # (batch 50 item 4). Each figure column is measured on its own figures and on its own header: a
    # column wide enough for 12,345.67 was not wide enough for the label above it, so the English page cut "Basic after
    # proration" and the Chinese page split a word in half. A column is measured with its own total
    # too, because the total row prints a sum under it and a sum is a digit wider than the figures above. The width is
    # settled here, before any cell is built: a reportlab Paragraph keeps the font size it was created with, so
    # shrinking a style after the rows exist changes the measurement and not the page.
    from reportlab.pdfbase.pdfmetrics import stringWidth

    def column_texts(getter):
        return ([_money(_dec(getter(item))) for item in items]
                + [_money(printed_total([_dec(getter(item)) for item in items]))])

    figure_texts = []
    for column in earn_cols:
        figure_texts.append(column_texts(column[2]))
    figure_texts.append([_money(_printed_earn(item, earn_cols)) for item in items] + [_money(totals_earn)])
    for column in ded_cols:
        figure_texts.append(column_texts(column[2]))
    if has_ded:
        figure_texts.append([_money(_printed_ded(item, ded_cols)) for item in items] + [_money(totals_ded)])
    if has_carry:
        figure_texts.append(column_texts(lambda item: item.carried_out_amount))
    figure_texts.append([_money(_net_column(item)) for item in items] + [_money(totals_net)])
    if has_leave_cash:
        for column in OUTSIDE_COLUMNS:
            figure_texts.append(column_texts(column[2]))
    numeric_columns = n_cols - 3
    assert len(figure_texts) == numeric_columns, (len(figure_texts), numeric_columns)

    pad = 10  # room for the cell's own padding on both sides

    def amount_widths():
        """The width each figure column needs for its own figures. A zero prints a dash, narrower than any figure."""
        return [max([stringWidth(text, arabic_font, num_style.fontSize) for text in column] or [0]) + pad
                for column in figure_texts]

    def label_widths(whole_label):
        """The header's width in the font it is drawn in: the whole label, or the widest word it may break between."""
        widths = []
        for _key, label in columns[2:-1]:
            words = [label] if whole_label else (label.split() or [label])
            widths.append(max(stringWidth(word, font_name, sub_style.fontSize) for word in words) + pad)
        return widths

    narrow = max(8 * mm, stringWidth(str(len(items)), arabic_font, 8) + 8)
    # The date column holds the whole header on one line, not its longest word: a header broken over two lines read
    # "Payment" above "Date" in a sheet that goes to the general manager. The label is measured in
    # the page's own language, because measuring the Arabic label in a Latin font measured nothing and left the
    # English header unmeasured.
    header_labels = list(paid_labels.values()) + [L("تاريخ الصرف")]
    paid_w = max([stringWidth(text, font_name, sub_style.fontSize) for text in header_labels]
                 + [stringWidth("—", arabic_font, num_style.fontSize)]) + 12
    fixed = max(width * 0.16, 40 * mm)

    def figure_room():
        return width - paid_w - narrow - fixed

    # The order of concessions, so nothing breaks while anything else can give: the whole label on one line; then the
    # label breaking between its words; then the figures a point smaller, then the header type, each down to a floor a
    # printed sheet is still read at; then the name column and the cell padding. A figure is never broken and never
    # clipped, which is what the earlier equal share and the later proportional squeeze both did.
    figure_widths = [max(a, b) for a, b in zip(amount_widths(), label_widths(True))]
    if sum(figure_widths) > figure_room():
        figure_widths = [max(a, b) for a, b in zip(amount_widths(), label_widths(False))]
    # Each side gives way only for its own reason: the figures shrink when the figures alone no longer fit, the header
    # type when the labels alone no longer do. Shrinking the figures for a header problem made a wide sheet print its
    # money a point smaller than it had to.
    while sum(amount_widths()) > figure_room() and num_style.fontSize > 6.0:
        num_style.fontSize = max(6.0, num_style.fontSize - 0.5)
        num_style.leading = num_style.fontSize + 2.5
        figure_widths = [max(a, b) for a, b in zip(amount_widths(), label_widths(False))]
    while sum(label_widths(False)) > figure_room() and sub_style.fontSize > 5.5:
        sub_style.fontSize = max(5.5, sub_style.fontSize - 0.5)
        sub_style.leading = sub_style.fontSize + 2.0
        figure_widths = [max(a, b) for a, b in zip(amount_widths(), label_widths(False))]
    if sum(figure_widths) > figure_room():
        fixed = 26 * mm
    if sum(figure_widths) > figure_room():
        pad = 6
        figure_widths = [max(a, b) for a, b in zip(amount_widths(), label_widths(False))]
    if sum(figure_widths) > figure_room():
        # A sheet carrying every column at once can still be wider than the page: the header gives up its word then,
        # and the figure keeps its own width.
        figure_widths = amount_widths()
    room = figure_room()
    spare = room - sum(figure_widths)
    if spare > 0:
        # What the figures and labels do not need is shared out, so the table still fills the page.
        figure_widths = [w + spare / numeric_columns for w in figure_widths]
    widths = rev([narrow, fixed] + figure_widths + [paid_w])

    def num(value, zero_dash=True):
        value = _dec(value)
        # The dash is for a cell that prints nothing: a figure under half a pound prints as 0, so the test is on the
        # printed value, not on the stored one (review of 8 Dec 2026, REG-7).
        if printed_pounds(value) == 0 and zero_dash:
            return Paragraph('<font color="%s">–</font>' % MUTED, num_style)
        return Paragraph(_money(value), num_style)

    def paid_label(item):
        return paid_labels.get(item.id, "—")

    earn_getters = {c[0]: c[2] for c in earn_cols}
    ded_getters = {c[0]: c[2] for c in ded_cols}
    carried_out_total = sum((_dec(i.carried_out_amount) for i in items), Decimal(0))

    def row_for(number, item):
        e_total = _printed_earn(item, earn_cols)
        d_total = _printed_ded(item, ded_cols)
        # The employee cell keeps the owner's order: the name on the first line, then the code and the department on
        # the second (Mo, 7 Dec 2026; variant A in the mockup had the code and department first). Two
        # paragraphs, not one with a line break: a single Arabic paragraph is re-ordered as a whole and printed its
        # second line above the first, which is exactly how the code and department ended up on top.
        row = [
            Paragraph(str(number), num_style),
            [Paragraph(cell_(item_employee_name(item, language)), name_style),
             Paragraph(cell_(f"{item.employee_code_snapshot} · {item_department(item, language)}"), name_style)],
        ]
        row += [num(g(item)) for g in earn_getters.values()] + [num(e_total)]
        row += [num(g(item)) for g in ded_getters.values()]
        if has_ded:
            row += [num(d_total)]
        if has_carry:
            row += [num(item.carried_out_amount)]
        # The net is the sheet's most important figure: a zero net means the employee has nothing due, which is a
        # figure, not a blank. Only the rounding gap keeps the dash (8 Dec 2026 decisions item 12 (PROJECT_DECISIONS_NOTEBOOK_AR.md) — printed = stored = paid).
        row += [num(_net_column(item), False)]
        if has_leave_cash:
            row += [num(c[2](item)) for c in OUTSIDE_COLUMNS]
        row += [Paragraph(cell_(paid_label(item)), num_style)]
        return row

    rows = [row_for(n, i) for n, i in enumerate(items, 1)]
    # Every printed total is the sum of the printed lines above it, never the exact sum rounded once: with whole
    # pounds a column of 0.40 / 0.40 / 0.40 prints three dashes and used to total 1 (Mo, 6 Dec 2026 22:17-22:19; 7 Dec 2026).
    total_row = [Paragraph("", num_style), Paragraph(cell_(T("total")), name_style)]
    total_row += [num(printed_total([_dec(g(i)) for i in items]), False) for g in earn_getters.values()]
    total_row += [num(printed_total([_printed_earn(i, earn_cols) for i in items]), False)]
    total_row += [num(printed_total([_dec(g(i)) for i in items]), False) for g in ded_getters.values()]
    if has_ded:
        total_row += [num(printed_total([_printed_ded(i, ded_cols) for i in items]), False)]
    if has_carry:
        total_row += [num(printed_total([_dec(i.carried_out_amount) for i in items]), False)]
    total_row += [num(printed_total([_net_column(i) for i in items]), False)]
    if has_leave_cash:
        total_row += [num(printed_total([c[2](i) for i in items]), False) for c in OUTSIDE_COLUMNS]
    total_row += [Paragraph("", num_style)]

    # Two header rows: group bands over earnings and deductions.
    n_earn, n_ded = len(earn_cols) + 1, len(ded_cols) + 1
    group_row = [""] * n_cols
    label_row = [Paragraph(cell_(label), sub_style) for _, label in columns]

    data = [rev(group_row), rev(label_row)] + [rev(r) for r in rows] + [rev(total_row)]

    def span_cols(start, count):  # logical start index -> drawing indexes
        if not rtl:
            return start, start + count - 1
        a, b = n_cols - 1 - (start + count - 1), n_cols - 1 - start
        return a, b

    e_a, e_b = span_cols(2, n_earn)
    d_a, d_b = span_cols(2 + n_earn, n_ded)
    data[0][e_a] = Paragraph(cell_(L("المستحقات")), head_style)
    if has_ded:
        data[0][d_a] = Paragraph(cell_(L("الخصومات")), head_style)
    table = LongTable(data, colWidths=widths, repeatRows=2, hAlign="RIGHT" if rtl else "LEFT")

    last = len(data) - 1
    band_style = [("SPAN", (e_a, 0), (e_b, 0)), ("BACKGROUND", (e_a, 0), (e_b, 0), colors.HexColor(GOLD_DARK))]
    if has_ded:
        band_style += [("SPAN", (d_a, 0), (d_b, 0)), ("BACKGROUND", (d_a, 0), (d_b, 0), colors.HexColor(NAVY))]
    table.setStyle(TableStyle([
        *band_style,
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor(SOFT)),
        ("LINEBELOW", (0, 1), (-1, 1), 1.0, colors.HexColor(GOLD)),
        ("LINEBELOW", (0, 2), (-1, last - 1), 0.4, colors.HexColor(LINE)),
        ("BACKGROUND", (0, 2), (-1, last - 1), colors.white),
        ("BACKGROUND", (0, last), (-1, last), colors.HexColor(SOFT)),
        ("LINEABOVE", (0, last), (-1, last), 1.0, colors.HexColor(GOLD)),
        ("BACKGROUND", (0, 2), (0, last - 1), colors.HexColor("#FDFBF6")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(LINE)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)

    # The workbook's two notes belong on the printed sheet as well: the sheet's own note, and the months whose
    # allowances were never recorded, which must not read as a month of zeroes (review of 9 Dec 2026, REG-B).
    note_style = ParagraphStyle("RGNote", parent=cell_style, fontSize=8, leading=11, textColor=colors.HexColor(MUTED))
    story += [Spacer(1, 6 * mm), Paragraph(cell_(T("note")), note_style)]
    # The carried column is part of the net's arithmetic, not a second deduction beside it: without this line the same
    # 300 reads as "added back" on the source month and "taken off" on the next one (14 Dec 2026). A note only: no
    # column, no figure and no order on the sheet changes.
    if has_carry:
        story += [Paragraph(cell_(T("carry_note")), note_style)]
    from app.payroll_allowances import employees_without_this_month_allowances
    gap_names = employees_without_this_month_allowances(db, run, items)
    if gap_names:
        story += [Paragraph(cell_(T("allowance_gap")), note_style),
                  Paragraph(cell_("، ".join(gap_names)), note_style)]

    story += [Spacer(1, 12 * mm)]

    sig_style = ParagraphStyle("RGSig", parent=cell_style, fontSize=9, leading=12)
    sig_labels = [T("sig_prepared"), T("sig_reviewed"), T("sig_approved")]
    # Gaps between the three lines: draw as separate cells with spacer columns.
    gap = 12 * mm
    cell_w = (width - 2 * gap) / 3
    sig = LongTable(
        [[Paragraph(cell_(sig_labels[2]), sig_style), "", Paragraph(cell_(sig_labels[1]), sig_style), "", Paragraph(cell_(sig_labels[0]), sig_style)]],
        colWidths=[cell_w, gap, cell_w, gap, cell_w],
    )
    sig.setStyle(TableStyle([
        ("LINEABOVE", (0, 0), (0, 0), 0.6, colors.HexColor("#8A94A3")),
        ("LINEABOVE", (2, 0), (2, 0), 0.6, colors.HexColor("#8A94A3")),
        ("LINEABOVE", (4, 0), (4, 0), 0.6, colors.HexColor("#8A94A3")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(KeepTogether([sig]))

    def cream_page(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(PAGE_BACKGROUND))
        canvas.rect(0, 0, page[0], page[1], stroke=0, fill=1)
        canvas.restoreState()

    # Every page carries the hotel, the register title, the period and page x of y (batch 50 item 3):
    # past page one the sheet had only the column header.
    # The footer names the document in the page's own language, taken from the same three-language title the page
    # itself prints (T("title")). It used to call L('كشف الرواتب'), which has no English or Chinese entry, so the
    # English and Chinese registers carried an Arabic title in their footer (reviewer3, 8 Dec 2026).
    footer_text = (f"{HOTEL_NAME}{_TITLE_SEP}{T('title')}{_TITLE_SEP}{period}{_TITLE_SEP}"
                   f"{L('استُخرج في:')} {generated_at.strftime('%d/%m/%Y %H:%M')}")
    document.build(
        story, onFirstPage=cream_page, onLaterPages=cream_page,
        # 11 mm from the paper edge, not 7: the footer sat 6.4 mm from it, inside the 6.35 mm no laser printer can
        # reach, so it was cut or the whole sheet was scaled down to fit (10 Dec 2026). The bottom margin is
        # 14 mm, so the footer still sits below the last table row.
        canvasmaker=_NumberedCanvas.build(font_name, footer_text, language, cell_ if language == "zh" else None,
                                          footer_y_mm=11, header_text=footer_text),
    )
    return output.getvalue()


def build_payroll_register_xlsx(db: Session, run: PayrollRun, generated_at, language: str = "ar") -> bytes:
    """The same register as the PDF, as an Excel workbook: same columns, same order, same figures.

    Columns that are zero for every employee stay out exactly as on the printed register, and the
    note that says so travels with the sheet, so an exported copy cannot be read as a full list.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    items = list(db.scalars(
        select(PayrollItem).where(PayrollItem.payroll_run_id == run.id).order_by(PayrollItem.employee_code_snapshot)
    ))
    # REG-6: the sheet prints the date the money actually left, from the recorded payments, and an
    # unpaid row prints a dash instead of the run's planned pay date. The run's pay date stays in the header.
    paid_by_item = _paid_dates(db, items)

    def paid_date_label(item):
        return paid_by_item.get(item.id, "—")
    idx = _LANG_INDEX.get(language, 0)

    def T(key):
        return TEXT[key][idx]

    def L(text):
        return _L(text, language)

    earn_cols, ded_cols = register_columns(items)
    earn_cols, ded_cols = _with_rounding_gap_line(items, earn_cols, ded_cols)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = T("title")
    sheet.sheet_view.rightToLeft = language == "ar"
    value_align = "right" if language == "ar" else "left"
    money = "#,##0"  # whole pounds, as the PDF prints them (final-review choices:41 — the register prints whole pounds (7 Dec 2026 11:30)) 
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="24415E")
    head_font = Font(bold=True, color="FFFFFF")
    total_fill = PatternFill("solid", fgColor="FDF6E4")

    month_text = L(f"{_AR_MONTHS[run.period_start.month - 1]} {run.period_start.year}")
    from app.print_amounts import period_range
    period = period_range(run.period_start, run.period_end)

    sheet.append([HOTEL_NAME])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet.append([f"{T('title')} · {month_text}"])
    sheet["A2"].font = Font(bold=True, size=12)
    sheet.append([f"{T('period')} {period} · {T('pay_date')} {run.pay_date.strftime('%d/%m/%Y')}"])
    _full_width(sheet, 3)
    sheet.append([])

    # The panel above the table prints the same figures as the total row beneath it: the sum of the printed lines,
    # so three printed 396s read 1,188 in both places instead of 1,188 below and 1,187 above (8 Dec 2026 decisions item 14 (PROJECT_DECISIONS_NOTEBOOK_AR.md) — the total is the sum of the printed cells).
    totals_earn = printed_total([_printed_earn(i, earn_cols) for i in items])
    totals_ded = printed_total([_printed_ded(i, ded_cols) for i in items])
    totals_net = printed_total([_net_column(i) for i in items])
    totals_leave = printed_total([c[2](i) for c in OUTSIDE_COLUMNS for i in items])
    sheet.append([])

    # The sheet carries the page's columns: an all-zero column stays out here too (variant A), and the note below
    # still says so, because a hidden column is invisible in a sheet that can be sorted.
    has_ded = any(_dec(c[2](i)) != 0 for c in ded_cols for i in items)
    has_carry = any(_dec(i.carried_out_amount) != 0 for i in items)
    has_leave_cash = any(_dec(c[2](i)) != 0 for c in OUTSIDE_COLUMNS for i in items)
    # Measured on the columns before the gap line is added, so the gap never counts itself.
    base_earn, base_ded = register_columns(items)
    broken = _gap_is_rounding_only(items, base_earn, base_ded)
    if broken:
        raise PayrollRegisterNotReadable(broken)
    headers = [T("employee"), L("القسم")] + [L(c[1]) for c in earn_cols] + [L("إجمالي المستحقات")]
    headers += [L(c[1]) for c in ded_cols]
    if has_ded:
        headers += [L("إجمالي الخصومات")]
    if has_carry:
        headers += [L("مرحَّل إلى الشهر التالي")]
    headers += [L("صافي المستحق")]
    if has_leave_cash:
        headers += [L(c[1]) for c in OUTSIDE_COLUMNS]
    # The date the money actually left, not the run's planned pay date (REG-6, 8 Dec 2026).
    headers += [L("تاريخ الصرف الفعلي")]
    sheet.append(headers)
    header_row = sheet.max_row
    for cell in sheet[sheet.max_row]:
        cell.font = head_font
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def printed_cell(item, column):
        """One printed money cell: whole pounds, the same rule every other printed figure follows.

        The cells used to carry the raw figure under a whole-pound display format, so a row could read 1,188 on screen
        while the total row beneath it added the printed 1,187 (reviewer3 M3 on 438ce82). Nothing here rounds the
        stored amounts; only what the sheet prints.
        """
        return printed_pounds(_dec(column(item)))

    def row_values(item):
        # The name and the code on one line, the department in its own column: the overlap came from the Arabic
        # department beside the Latin code inside one cell, and the department is not in that cell any more (
        # 10 Dec 2026). On the Arabic sheet the name leads, so the cell opens with the paragraph's own direction.
        values = [f"{item_employee_name(item, language)} · {item.employee_code_snapshot}",
                  item_department(item, language)]
        values += [float(printed_cell(item, c[2])) for c in earn_cols]
        values.append(float(printed_pounds(sum((printed_cell(item, c[2]) for c in earn_cols), Decimal(0)))))
        values += [float(printed_cell(item, c[2])) for c in ded_cols]
        if has_ded:
            values.append(float(printed_pounds(sum((printed_cell(item, c[2]) for c in ded_cols), Decimal(0)))))
        if has_carry:
            values.append(float(printed_pounds(_dec(item.carried_out_amount))))
        values.append(float(printed_pounds(_net_column(item))))
        if has_leave_cash:
            values += [float(printed_pounds(_dec(c[2](item)))) for c in OUTSIDE_COLUMNS]
        values.append(paid_date_label(item))
        return values

    for item in items:
        sheet.append(row_values(item))
        for cell in sheet[sheet.max_row][1:]:
            cell.number_format = money

    totals = [T("total"), ""]
    totals += [float(sum((printed_cell(i, c[2]) for i in items), Decimal(0))) for c in earn_cols]
    totals.append(float(totals_earn))
    totals += [float(sum((printed_cell(i, c[2]) for i in items), Decimal(0))) for c in ded_cols]
    if has_ded:
        totals.append(float(totals_ded))
    if has_carry:
        totals.append(float(sum((printed_pounds(_dec(i.carried_out_amount)) for i in items), Decimal(0))))
    totals.append(float(totals_net))
    if has_leave_cash:
        totals.append(float(totals_leave))
    sheet.append(totals)
    for cell in sheet[sheet.max_row]:
        cell.font = bold
        cell.fill = total_fill
        if cell.column > 1:
            cell.number_format = money

    sheet.append([])
    sheet.append([T("note")])
    _full_width(sheet, sheet.max_row)
    if has_carry:
        sheet.append([T("carry_note")])
        _full_width(sheet, sheet.max_row)
    from app.payroll_allowances import employees_without_this_month_allowances
    gap_names = employees_without_this_month_allowances(db, run, items)
    if gap_names:
        # Allowances are not carried automatically, so a month with none recorded must not look like a month of
        # zeroes without anyone noticing.
        sheet.append([T("allowance_gap")])
        _full_width(sheet, sheet.max_row)
        sheet.append(["، ".join(gap_names)])
        _full_width(sheet, sheet.max_row)
    sheet.append([])
    # The labels sit in the first cell of their own merged block (1, 4 and 7). Written at 1, 3 and 5 they fell inside
    # the blocks that start before them, and a merged block keeps only its top-left value, so only the first label ever
    # printed (reviewer 3, 8 Dec 2026; measured on the built file: A12 had the label, D12 and G12 were empty).
    sheet.append([T("sig_prepared"), "", "", T("sig_reviewed"), "", "", T("sig_approved")])
    # Each signature label spans its own block of columns: at 14 units a label was cut to "General manager".
    for start, end in ((1, 3), (4, 6), (7, 9)):
        sheet.merge_cells(start_row=sheet.max_row, start_column=start, end_row=sheet.max_row, end_column=end)
    for cell in sheet[sheet.max_row]:
        if cell.value:
            cell.font = bold
    sheet.append([])
    sheet.append([HOTEL_NAME])
    sheet.append([L("استُخرج في:"), generated_at.strftime("%d/%m/%Y %H:%M")])
    sheet.merge_cells(start_row=sheet.max_row, start_column=2, end_row=sheet.max_row, end_column=4)
    sheet.cell(row=sheet.max_row, column=2).alignment = Alignment(horizontal=value_align)

    # The employee column fits the longest "name · code" cell in this language instead of a fixed width that cut names.
    employee_width = max(
        _cell_units(T("employee")),
        *(_cell_units(row_values(item)[0]) for item in items),
    )
    # Where the cell is still wider than the column it wraps onto as many lines as it needs instead of being cut at
    # the column edge or run into the salary column (only the name printed on AR page 79). The width comes from the
    # drawn font's real advances.
    column_width = min(round(employee_width) + 2, 46)
    sheet.column_dimensions["A"].width = column_width
    for row_index in range(header_row + 1, sheet.max_row + 1):
        cell = sheet.cell(row=row_index, column=1)
        if not isinstance(cell.value, str):
            continue
        lines = sum(_wrapped_lines(part, column_width) for part in cell.value.split("\n"))
        cell.alignment = Alignment(wrap_text=True, vertical="top", horizontal=value_align)
        if lines > 1:
            sheet.row_dimensions[row_index].height = 15 * lines
    for column in range(2, len(headers) + 1):
        sheet.column_dimensions[sheet.cell(row=1, column=column).column_letter].width = 14
    # The department column holds a whole department name: at the figure width a name broke inside a word.
    department_width = max(
        _cell_units(L("القسم")),
        *(_cell_units(item_department(item, language)) for item in items),
    )
    sheet.column_dimensions["B"].width = min(max(round(department_width) + 2, 14), 26)
    # The header height follows the longest title wrapped at its own column's width, in this language. A fixed 34 cut
    # the Arabic «خصم تأخير/انصراف مبكر» to three lines and dropped «مبكر», while English and Chinese fitted (
    # 10 Dec 2026). It is measured after the widths are set: the width is what decides how many lines a title needs.
    header_lines = 1
    for column in range(1, len(headers) + 1):
        head_cell = sheet.cell(row=header_row, column=column)
        label = head_cell.value if isinstance(head_cell.value, str) else ""
        width = sheet.column_dimensions[head_cell.column_letter].width or 14
        header_lines = max(header_lines, _wrapped_lines(label, width))
    # 15 points a line cut the Arabic second line, so each line gets 18; and the row keeps one spare line, because a
    # wrapped line in Arabic sits lower than the Latin line height the count assumes (10 Dec 2026).
    sheet.row_dimensions[header_row].height = (header_lines + 1) * 18
    sheet.freeze_panes = sheet.cell(row=header_row + 1, column=2)
    from app.print_layout import place_xlsx_logo
    # Logo in A1 beside the hotel name. The Excel sheet flows over as many pages as the staff need (7 Dec 2026,
    # item AB): forcing one page printed sixty employees at about 2pt. The PDF path is unchanged.
    place_xlsx_logo(sheet, title_row_logo=True, title_rows=f"1:{header_row}")
    output = BytesIO()
    neutralize_formula_cells(workbook)  # typed names/positions are text, never formulas (device sync can carry any text)
    workbook.save(output)
    return output.getvalue()
