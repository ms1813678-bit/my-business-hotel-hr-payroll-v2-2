"""Per-employee payslip (قسيمة راتب) as a printable one-page PDF."""
from __future__ import annotations

from calendar import monthrange
from decimal import Decimal
from io import BytesIO

from app.localized_names import item_department, item_employee_name, item_position
from app.print_amounts import fmt_pounds, printed_pounds, printed_total
from app.print_layout import TITLE_SEPARATOR as _TITLE_SEP
from app.report_builder import _L, _fmt_count
from app.xlsx_safety import neutralize_formula_cells

# Cream / gold palette picked by the owner (design 1 layout, design 3 colours).
CREAM = "#FAF8F4"
PAGE_BACKGROUND = "#FFFFFF"   # Mo, 4 Dec 2026 22:40: printed and exported pages are white, to save ink
GOLD = "#B79A5B"
GOLD_DARK = "#8A7340"
INK = "#1C2430"
LINE = "#E5DEC9"
NAVY = "#2F4163"
HOTEL_NAME = "M.Y. Business Hotel"


def _count_unit(language, count, unit, dual):
    """A count with its unit. Arabic prints the dual for two without the digit (Mo, 5 Dec 2026)."""
    if language == "ar" and count == 2:
        return f"({dual})"
    return f"({_fmt_count(count)} {unit})"


def _zero(value) -> bool:
    return value is None or float(value) == 0.0


class PayslipAdvanceScheduleMismatch(RuntimeError):
    """The installments scheduled for this run do not add up to the advance deducted on it.

    A payslip prints the plan beside the figure, so the two have to be the same money. A whole pound of difference is
    the most whole-pound rounding of one installment can produce; more than that is a disagreement between the
    schedule and the deduction, and the page is not printed (10 Dec 2026).
    """

    def __init__(self, scheduled, deducted):
        self.scheduled = scheduled
        self.deducted = deducted
        super().__init__(
            f"Advance installments scheduled for this run add up to {scheduled}, the advance deducted is {deducted}."
        )


ADVANCE_PLAN = 'قسط {number} من {count} — {amount} من {principal}'


def advance_schedule(item):
    """The installment the advance deduction on this payslip is paying, or None when no schedule is linked.

    No schedule prints nothing extra: a plan invented on the sheet would be a promise the hotel never made. The
    schedule is read from the rows payroll applied in this run, so the page shows what was actually taken. An item
    that is not a mapped row (a plain object a test builds, or one never added to a session) has no applied rows to
    read, and asking the session about it raises instead of answering: the question is only put when there is an
    instance to put it to, the same guard `_stored_day_rates` carries (10 Dec 2026).
    """
    from sqlalchemy import select
    from sqlalchemy.orm import object_session

    from app.models import AdvanceInstallment, AdvanceRequest

    db = object_session(item) if hasattr(item, "_sa_instance_state") else None
    if db is None or not getattr(item, "payroll_run_id", None):
        return None
    applied = db.scalars(
        select(AdvanceInstallment)
        .join(AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id)
        .where(AdvanceRequest.employee_id == item.employee_id,
               AdvanceInstallment.applied_payroll_run_id == item.payroll_run_id)
        .order_by(AdvanceInstallment.installment_number)
    ).all()
    if not applied:
        return None
    request_id = applied[0].advance_request_id
    if any(row.advance_request_id != request_id for row in applied):
        # Two advances in one month: the numbering of one plan would misdescribe the other, so the sheet prints the
        # deduction alone rather than a half-true plan.
        return None
    plan = db.scalars(
        select(AdvanceInstallment).where(AdvanceInstallment.advance_request_id == request_id)
        .order_by(AdvanceInstallment.installment_number)
    ).all()
    from app.forms_advance import printed_installments
    principal = sum((Decimal(str(row.amount)) for row in plan), Decimal(0))
    printed = printed_installments(tuple(Decimal(str(row.amount)) for row in plan), principal)
    numbers = [row.installment_number for row in plan]
    index = numbers.index(applied[0].installment_number) if applied[0].installment_number in numbers else 0
    return {"amount": printed[index],
            "principal": printed_pounds(principal), "number": applied[0].installment_number, "count": len(plan),
            # The figure this payslip deducts is the installment applied in this run, so that is what the deduction
            # has to match; the plan's total is context printed beside it.
            "scheduled": printed[index]}


def advance_plan_note(item, L, zh=None) -> str:
    """The installment line printed beside the advance deduction, or '' when no schedule is linked.

    Raises PayslipAdvanceScheduleMismatch when the schedule and the deduction are more than a pound apart.
    """
    schedule = advance_schedule(item)
    if schedule is None:
        return ""
    deducted = printed_pounds(Decimal(str(getattr(item, "advance_deduction", 0) or 0)))
    if abs(schedule["scheduled"] - deducted) > 1:
        raise PayslipAdvanceScheduleMismatch(schedule["scheduled"], deducted)
    def build(translate):
        return translate(ADVANCE_PLAN).format(
            number=schedule["number"], count=schedule["count"],
            amount=fmt_pounds(schedule["amount"]), principal=fmt_pounds(schedule["principal"]))
    return build(L), build(zh) if zh else None


def deduction_entries(item, L, language: str = "ar", zh=None) -> list:
    """The payslip's deduction lines as dicts carrying the printed label, the Chinese label and the amount.

    A cancelled line stays visible, with its reason in the audit log, so the listed lines always add up to the
    net: gross minus these amounts is what the employee is paid. Same helper as the engine
    (payroll_workflow.deduction_line_amounts), so no total can disagree with it. ``zh`` is the Chinese translator
    for the bilingual payslip; without it the Chinese label is None.
    """
    from app.payroll_workflow import cancelled_deduction_columns, deduction_line_amounts
    effective = deduction_line_amounts(item)
    cancelled = cancelled_deduction_columns(item)
    entries = []

    def add(key, amount, ar_extra="", zh_extra="", column=None):
        mark = f" ({L('ملغى')})" if column in cancelled else ""
        zh_mark = f" ({zh('ملغى')})" if zh and column in cancelled else ""
        entries.append({"label": f"{L(key)}{ar_extra}{mark}",
                        "zh": (f"{zh(key)}{zh_extra}{zh_mark}" if zh else None), "amount": amount})

    if not _zero(item.absence_deduction) or "absence_deduction" in cancelled:
        day_word = L("يوم")
        if language == "en" and item.absence_days == 1 and day_word == "days":
            # English inflects; Arabic and Chinese forms already fit count 1.
            day_word = "day"
        ar_extra = " " + _count_unit(language, item.absence_days, day_word, "يومان")
        zh_extra = " " + _count_unit("zh", item.absence_days, zh("يوم"), "يومان") if zh else ""
        add("خصم الغياب", effective["absence_deduction"], ar_extra, zh_extra, "absence_deduction")
    for key, column in [
        ("خصم تأخير/انصراف مبكر", "lateness_deduction"),
        ("حصة التأمين", "insurance_share"),
        ("الضرائب", "taxes"),
        ("خصومات أخرى", "other_deductions"),
        ("خصم السلف", "advance_deduction"),  # its plan, when one is linked, is added in the loop below
        ("خصم الجزاءات", "staff_sanction_amount"),
        ("مرحّل من الشهر السابق", "carried_in_deduction"),
    ]:
        if not _zero(getattr(item, column)) or column in cancelled:
            if column == "advance_deduction":
                plan = advance_plan_note(item, L, zh)
                if plan:
                    # The plan travels in the same cell as the label: a figure the employee can check against the
                    # schedule the hotel signed, printed beside the amount taken this month (10 Dec 2026).
                    entries.append({"label": f"{L(key)} ({plan[0]})",
                                    "zh": (f"{zh(key)} ({plan[1]})" if zh and plan[1] else None),
                                    "amount": effective[column]})
                    continue
            add(key, effective[column], column=column)
    return entries


def deduction_lines(item, L, language: str = "ar") -> list:
    """The payslip's deduction lines as (label, amount), cancelled lines included at zero and marked."""
    return [(entry["label"], entry["amount"]) for entry in deduction_entries(item, L, language)]


def deduction_day_detail(item) -> list:
    """The stored per-day basis of this payslip's absence and lateness lines: the day, its rate, its weight.

    Read from the rows payroll wrote when it priced the month, so the sheet shows the basis the figure came from.
    A month whose salary changed inside it has no single daily price, and the detail is where that becomes visible.
    An item with no stored rows (built before the day rates existed) returns nothing: the sheet prints no basis it
    cannot show rather than a rate that never applied to every day.

    The rate here is the monthly basic in force on that day, not a day's price: the divisor that turns it into the
    deduction is printed with every line, so a reader can redo the arithmetic on the sheet and reach the figure
    beside it (Mo, 10 Dec 2026 — no message id: the note printed "8,000 × 1" next to a deduction of 857,
    which reads as 24,000).
    """
    from app.payroll_workflow import _stored_day_rates

    order = {"absence": 0, "lateness": 1, "early_leave": 1}
    # A lateness figure HR typed is not priced from these days, so the sheet prints no basis for it.
    if getattr(item, "lateness_manual", False):
        order.pop("lateness", None)
        order.pop("early_leave", None)
    # The same for absence days HR typed as a number: those days carry no dates, the figure is not priced from the
    # rows, and a basis the sheet did not use would be a false explanation of the amount beside it.
    if getattr(item, "absence_days_manual", False):
        order.pop("absence", None)
    detail = []
    for (kind, day), row in sorted(_stored_day_rates(item).items(),
                                   key=lambda kv: (kv[0][1], order.get(kv[0][0], 9))):
        if kind not in order:
            continue
        detail.append({"kind": kind, "day": day, "rate": Decimal(str(row.rate)),
                       "quantity": Decimal(str(row.quantity)),
                       "label": "خصم الغياب" if kind == "absence" else "خصم تأخير/انصراف مبكر"})
    return detail


def _detail_lines(head: str, terms: list, tail: str, font_name: str, size: float, width: float,
                  latin_font: str | None = None) -> list:
    """The per-day basis packed into printed lines that each fit, the label on the first and the result on the last.

    The arithmetic is one left-to-right run inside an Arabic line, and a right-to-left paragraph that has to wrap an
    over-long run puts its last part on the first line: the days printed newest first and the result landed before the
    figures it belongs to. Each line is short enough to stay on one visual line, so the order is
    the order printed.
    """
    import re

    from reportlab.pdfbase.pdfmetrics import stringWidth

    # A term that the packer thinks just fits can still be wrapped by the paragraph, so the line is kept short of
    # the frame: the reshaped Arabic glyphs and the two fonts a Chinese line mixes both measure a little narrower here
    # than they print.
    limit = width * 0.90

    def wide(text):
        """The line's width in the fonts it is drawn in: a Chinese page draws its digits in the Latin font."""
        if latin_font is None:
            return stringWidth(text, font_name, size)
        total = 0.0
        for part in re.split(r"([\u3000-\u303f\u3400-\u9fff\uff00-\uffef]+)", text):
            if part:
                total += stringWidth(part, font_name if re.fullmatch(
                    r"[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]+", part) else latin_font, size)
        return total

    lines, current = [], ""
    for term in terms:
        candidate = term if not current else f"{current} · {term}"
        # The label is on the first line only, so only that line is measured with it.
        lead = head if not lines else ""
        if current and wide(lead + candidate) > limit:
            lines.append(current)
            current = term
        else:
            current = candidate
    closing = f"{current} {tail}" if current else tail
    lead = head if not lines else ""
    if current and wide(lead + closing) > limit:
        # The result stays on a line that carries a figure, so nobody reads it as the result of the line above.
        terms_on_line = current.split(" · ")
        if len(terms_on_line) > 1:
            lines.append(" · ".join(terms_on_line[:-1]))
            current = f"{terms_on_line[-1]} {tail}"
        else:
            lines.append(current)
            current = tail
    else:
        current = closing
    lines.append(current)
    return [head + lines[0]] + lines[1:]


def _rate_text(value) -> str:
    """A stored monthly basic as the reader needs it to redo the division: its piastres only when it has any."""
    text = f"{Decimal(str(value)):,.2f}"
    return text[:-3] if text.endswith(".00") else text


def _quantity_text(value: Decimal) -> str:
    """A weight as a person reads it: a whole number when it is whole, else the number itself."""
    value = Decimal(value)
    if value == value.to_integral_value():
        return str(int(value))
    return f"{value.normalize():f}"


def _stored_net(item) -> Decimal:
    """The net actually paid on this payslip: the stored net_pay ."""
    return Decimal(str(getattr(item, "net_pay", 0) or 0))


class PayslipDoesNotAddUpError(RuntimeError):
    """The printed lines do not reach the stored net by more than whole-pound rounding allows.

    10 Dec 2026: a payslip is the page the employee holds, so a page whose lines do not sum to its own net is
    refused instead of printed, and HR is told the record needs recomputation. A rounding difference inside the
    allowance still prints its own line: that is sound arithmetic, not a fault. The figures travel on the error and
    the screen words them, so the message itself carries no printed label.
    """

    def __init__(self, gross, net, gap):
        self.gross, self.net, self.gap = gross, net, gap
        super().__init__(f"payslip lines do not add up: lines {gross}, stored net {net}, gap {gap}")


def printed_remaining(printed_net, paid_total):
    """Remaining as the payslip prints it: the printed net minus the printed paid figure, never below zero.

    Mo, WhatsApp 6 Dec 2026 22:17–22:19: every printed total equals the sum of the printed lines, so the remaining figure
    is derived from the printed net rather than from the stored net_pay (the same sheet showed Net 6,002 against
    Remaining 6,001; final-review choices:41 — the net prints the amount actually paid, 7 Dec 2026 11:30). A blank
    sheet has no remaining line at all.
    """
    if printed_net is None:
        return None
    return max(printed_net - printed_pounds(paid_total), Decimal("0"))


def period_range(run):
    """The pay period as one isolated left-to-right run (see print_amounts.period_range for why)."""
    from app.print_amounts import period_range as _range

    return _range(run.period_start, run.period_end)


def printed_payslip_lines(item) -> dict:
    """The payslip's own printed figures: whole-pound rows, their two totals, and the gap line.

    One implementation for the printed page and for any screen that shows the same lines. The payroll run screen
    printed two-decimal components beside a whole-pound net, so a prorated month left half a pound unexplained and
    HR had no line to read it from (11 Dec 2026). No stored figure changes here: this only says what the page prints,
    and it refuses with the page's own error when the rows cannot reach the net.
    """
    from app.allowance_catalog import total as allowance_total
    from app.print_amounts import printed_pounds, printed_total, rounding_gap

    earnings = [item.base_salary]
    for amount in (item.attendance_bonus, item.performance_bonus, item.occupancy_bonus, item.other_bonus,
                   item.staff_reward_amount, item.overtime_amount, allowance_total(item), item.leave_cash_amount):
        if not _zero(amount):
            earnings.append(amount)
    deductions = [entry["amount"] for entry in deduction_entries(item, lambda text: text)]
    gross = printed_total(earnings)
    total_deductions = printed_total(deductions)
    net = printed_pounds(max(_stored_net(item), Decimal(0)))
    # The page's own equation is earnings - deductions + carried = net: a carried row prints the carry as its own
    # band between the deductions and the net, so the carry is part of the arithmetic rather than an exemption from
    # it. This check used to switch itself off whenever the row carried money, so a carried page could print a net
    # its own lines could not reach (14 Dec 2026). A shortfall row still comes out at zero: 1,000 earned against a
    # 1,001 deduction carries 1, and 1,000 - 1,001 + 1 = 0, so no pound is invented (review of 8 Dec 2026, PAY-5).
    carried_out = Decimal(str(item.carried_out_amount or 0))
    gap = rounding_gap(net, gross, total_deductions, carried_out)
    allowance = Decimal(len(earnings) + len(deductions)) / 2
    if gap and abs(gap) > allowance:
        raise PayslipDoesNotAddUpError(gross, net, abs(gap))
    return {"gross": gross, "deductions": total_deductions, "net": net, "gap": gap}


def build_payslip_pdf(run, item, payment_totals, generated_at, language: str = "ar", blank: bool = False,
                      settled_by_debt: bool = False) -> bytes:
    """Render one employee's payroll item as an A4 portrait payslip.

    ``payment_totals`` is the (paid, remaining, status) triple from
    payroll_workflow.payment_totals. All labels are authored in Arabic and
    translated through the i18n catalogs via ``_L``.
    """
    from app.reports import note_document_start

    note_document_start()
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, LongTable, SimpleDocTemplate, Spacer, TableStyle

    from app.reports import _cell_paragraph as Paragraph  # RTL line order for Arabic cells
    from app.reports import _pdf_cell, _pdf_font_name

    def L(text):
        return _L(text, language)

    # Blank print (Mo, 5 Dec 2026): the approved labels stay exactly as they are and every
    # value becomes an empty cell, so the sheet can be filled by hand.
    def _fmt(value):
        return "" if blank else fmt_pounds(value)

    if language == "zh":
        from app.reports import _pdf_cjk_font_name
        font_name = _pdf_cjk_font_name()
        from app.reports import _pdf_cell_cjk
        arabic_font = _pdf_font_name()

        def cell_(value):
            return _pdf_cell_cjk(value, arabic_font, western=False)
    else:
        font_name = _pdf_font_name()
        cell_ = lambda value: _pdf_cell(value, western=False)  # payroll vocabulary: digits unchanged
    # The Arabic+Chinese payslip prints the Chinese line under each Arabic label. This is the PAYSLIP's own decision, not
    # the reports' bilingual option (that one is 1 Dec 2026 12:51-13:41 and is refused for payroll documents in main.py):
    # Mo, 4 Dec 2026 22:36 «Signature and date each on one line, both languages together» and 22:38 «The amount-in-words
    # line gets a Chinese translation under the Arabic». Recorded in
    # /memory/knowledge/decisions/my-business-hotel-payroll-documents-and-allowances.md under «إعادة تصميم القسيمة».
    bilingual = language == "ar"
    # The document's direction follows its language: the Arabic payslip is RTL, the English and
    # the Chinese ones are LTR. No blanket flip for every language.
    rtl = language == "ar"
    if bilingual:
        from app.reports import _pdf_cell_cjk, _pdf_cjk_font_name
        zh_font = _pdf_cjk_font_name()
        zh_cell = lambda value: _pdf_cell_cjk(value, font_name, western=False)

    base_styles = getSampleStyleSheet()
    title_style = ParagraphStyle("PSTitle", parent=base_styles["Title"], fontName=font_name, fontSize=16, leading=20, alignment=TA_CENTER, spaceAfter=2 * mm)
    meta_style = ParagraphStyle("PSMeta", parent=base_styles["BodyText"], fontName=font_name, fontSize=9, leading=12, alignment=TA_CENTER)
    cell_style = ParagraphStyle("PSCell", parent=base_styles["BodyText"], fontName=font_name, fontSize=9.5, leading=12.5, alignment=TA_RIGHT, wordWrap=None)  # word-level wrap in all languages: CJK char-wrap splits pre-shaped Arabic mid-word; overlong CJK runs still split via splitLongWords
    header_style = ParagraphStyle("PSHeader", parent=cell_style, fontSize=10, leading=13, alignment=TA_CENTER, textColor=colors.white)
    amount_style = ParagraphStyle("PSAmount", parent=cell_style, alignment=TA_LEFT if rtl else TA_RIGHT)
    if bilingual:
        zh_cell_style = ParagraphStyle("PSZhCell", parent=cell_style, fontName=zh_font, fontSize=8, leading=10.5)
        zh_head_style = ParagraphStyle("PSZhHead", parent=header_style, fontName=zh_font, fontSize=8.5, leading=10.5)
        zh_title_style = ParagraphStyle("PSZhTitle", parent=title_style, fontName=zh_font, fontSize=12, leading=15)
        zh_meta_style = ParagraphStyle("PSZhMeta", parent=meta_style, fontName=zh_font, fontSize=9, leading=12)
        zh_net_style = ParagraphStyle("PSZhNet", parent=header_style, fontName=zh_font, fontSize=9.5, leading=12,
                                      alignment=TA_RIGHT)

    # A bilingual pair is one line of print. The Arabic half and its Chinese half never separate across a page break:
    # the pair used to split, leaving the Chinese half alone at the top of the next page (reviewer on 36ce4781, through
    # Instinct, 10 Dec 2026), so the first half of a pair carries keepWithNext and the second one follows it.
    keep_cell_style = ParagraphStyle("PSKeepCell", parent=cell_style, keepWithNext=True)
    keep_meta_style = ParagraphStyle("PSKeepMeta", parent=meta_style, keepWithNext=True)
    keep_title_style = ParagraphStyle("PSKeepTitle", parent=title_style, keepWithNext=True)

    def zh_of(text):
        """The Chinese line for a label, or None when the payslip is not the bilingual one."""
        return _L(text, "zh") if bilingual else None

    def label(ar_text, zh_text=None):
        """A printed label: one line, or the Arabic line with its Chinese line under it, the two never separated."""
        zh = (zh_text if zh_text is not None else _L(ar_text, "zh")) if bilingual else None
        if not zh or zh == ar_text:
            return Paragraph(cell_(L(ar_text)), cell_style)
        return [Paragraph(cell_(L(ar_text)), keep_cell_style), Paragraph(zh_cell(zh), zh_cell_style)]

    def head_label(ar_text):
        zh = _L(ar_text, "zh") if bilingual else None
        if not zh or zh == ar_text:
            return Paragraph(cell_(L(ar_text)), header_style)
        keep_header_style = ParagraphStyle("PSKeepHead", parent=header_style, keepWithNext=True)
        return [Paragraph(cell_(L(ar_text)), keep_header_style), Paragraph(zh_cell(zh), zh_head_style)]

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"{L('قسيمة راتب')} {item.employee_code_snapshot}",
        author="M.Y. Business Hotel HR System",
    )
    available_width = A4[0] - document.leftMargin - document.rightMargin

    period = ("." * 34 if blank else period_range(run))
    from app.print_layout import pdf_logo

    hotel_style = ParagraphStyle("PSHotel", parent=meta_style, fontName=_pdf_font_name(), fontSize=14, leading=18, textColor=colors.HexColor(INK))
    # Logo beside the hotel name, the way the clearance, the receipt, the cards and the report headers carry it
    #; it used to sit above the name.
    hotel_para = Paragraph(cell_(HOTEL_NAME), hotel_style)
    logo = pdf_logo("CENTER", height_mm=12)
    if logo:
        cells = [logo[0], hotel_para] if rtl else [hotel_para, logo[0]]
        widths = [available_width * 0.22, available_width * 0.78] if rtl else [available_width * 0.78, available_width * 0.22]
        letterhead = LongTable([cells], colWidths=widths)
        letterhead.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ]))
        story = [letterhead,
                 Spacer(1, 1.5 * mm),
                 HRFlowable(width="100%", thickness=1.2, color=colors.HexColor(GOLD), spaceBefore=0, spaceAfter=3 * mm),
                 ]
    else:
        story = [hotel_para, Spacer(1, 1.5 * mm),
                 HRFlowable(width="100%", thickness=1.2, color=colors.HexColor(GOLD), spaceBefore=0, spaceAfter=3 * mm)]
    story += [
        Paragraph(cell_(L("قسيمة راتب")), keep_title_style if bilingual else title_style),
        *([Paragraph(zh_cell("工资条"), zh_title_style)] if bilingual else []),
        # Mo, 4 Dec 2026 22:41 (approved preview): the header carries the period and no pay-date line.
        Paragraph(cell_(f"{L('الفترة:')} {period}"), meta_style),
        Spacer(1, 3 * mm),
    ]

    def value_cell(value):
        return Paragraph(cell_("" if blank else str(value)), cell_style)

    info_pairs = [
        (label("كود الموظف"), value_cell(item.employee_code_snapshot), label("الموظف"), value_cell(item_employee_name(item, language))),
        (label("القسم"), value_cell(item_department(item, language)), label("المسمى الوظيفي"), value_cell(item_position(item, language))),
    ]
    if rtl:
        # The label sits at the right edge and its value to its left, as in the approved preview.
        info_rows = [[value2, label2, value1, label1] for (label1, value1, label2, value2) in info_pairs]
        info_widths = [0.32, 0.18, 0.32, 0.18]
        shaded = [(1, 0), (1, -1), (3, 0), (3, -1)]
    else:
        info_rows = [[label1, value1, label2, value2] for (label1, value1, label2, value2) in info_pairs]
        info_widths = [0.18, 0.32, 0.18, 0.32]
        shaded = [(0, 0), (0, -1), (2, 0), (2, -1)]
    info_table = LongTable(
        info_rows,
        colWidths=[available_width * width for width in info_widths],
        hAlign="RIGHT" if rtl else "LEFT",
    )
    info_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor(LINE)),
        ("BACKGROUND", shaded[0], shaded[1], colors.HexColor("#F3EDE0")),
        ("BACKGROUND", shaded[2], shaded[3], colors.HexColor("#F3EDE0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(info_table)

    def money_rows(pairs):
        """Rows in the document's direction: Arabic prints the amount to the left of the item, English and Chinese
        print the item to the left of the amount ."""
        rows = []
        for text, zh_text, amount in pairs:
            item_cell = Paragraph(cell_(text), cell_style)
            if bilingual and zh_text and zh_text != text:
                item_cell = [item_cell, Paragraph(zh_cell(zh_text), zh_cell_style)]
            amount_cell = Paragraph(cell_(_fmt(amount)), amount_style)
            rows.append([amount_cell, item_cell] if rtl else [item_cell, amount_cell])
        return rows

    def _row(amount_cell, item_cell):
        """An amount cell and its item cell in the document's direction."""
        return [amount_cell, item_cell] if rtl else [item_cell, amount_cell]

    # Mo, 6 Dec 2026 22:17 (item 3): the base that has been prorated carries the name the rest
    # of the app already gives it, so "الأساسي" alone never means two different numbers in two documents.
    earnings = [(L("الأساسي بعد التناسب"), zh_of("الأساسي بعد التناسب"), item.base_salary)]
    for key, amount in [
        ("مكافأة حضور", item.attendance_bonus),
        ("مكافأة أداء", item.performance_bonus),
        ("مكافأة إشغال", item.occupancy_bonus),
        ("مكافآت أخرى", item.other_bonus),
        ("مكافآت الإجراءات", item.staff_reward_amount),
    ]:
        if not _zero(amount):
            earnings.append((L(key), zh_of(key), amount))
    if not _zero(item.overtime_amount):
        hours_word = L("ساعة")
        if language == "en" and item.overtime_hours == 1 and hours_word == "hours":
            # English inflects; Arabic and Chinese forms already fit count 1.
            hours_word = "hour"
        overtime_label = f"{L('قيمة الوقت الإضافي')} {_count_unit(language, item.overtime_hours, hours_word, 'ساعتان')}"
        overtime_zh = None
        if bilingual:
            overtime_zh = f"{_L('قيمة الوقت الإضافي', 'zh')} {_count_unit('zh', item.overtime_hours, _L('ساعة', 'zh'), 'ساعتان')}"
        earnings.append((overtime_label, overtime_zh, item.overtime_amount))
    from app.allowance_catalog import total as allowance_total
    if allowance_total(item):
        earnings.append((L("البدلات"), zh_of("البدلات"), allowance_total(item)))
    # Its own named line, inside the total: the cash-out is not salary but it is pay, added to the net in the month it
    # is approved (rules item 1, Mo's explicit approval 28 Nov 2026 16:32, wamid ...MEI0NTI0MzcA). Printed under the net
    # it read as a figure the employee was owed on top of it, and payment_totals() would not pay it.
    if not _zero(item.leave_cash_amount):
        earnings.append((L("بدل رصيد الإجازات"), zh_of("بدل رصيد الإجازات"), item.leave_cash_amount))
    gross = None if blank else printed_total([amount for _, _, amount in earnings])

    deduction_rows = deduction_entries(item, L, language, zh=(lambda text: _L(text, "zh")) if bilingual else None)
    deductions = [(entry["label"], entry["zh"], entry["amount"]) for entry in deduction_rows]
    total_deductions = None if blank else printed_total([entry["amount"] for entry in deduction_rows])

    # The page has to add up (Mo, 7 Dec 2026): printed earnings minus printed deductions equals the
    # printed net, and the net stays the stored amount that was paid. Whole-pound rounding can leave a pound or two
    # over, so one short line carries the difference, in whichever panel makes the page add up.
    # A net that stopped at zero with money carried forward is explained by the carried line below, not by a
    # rounding gap: 1,000 earned against a 1,001 deduction is a 1 carried forward, and a +1 gap line beside it
    # would invent a pound that does not exist (review of 8 Dec 2026, PAY-5).
    if not blank and gross is not None and total_deductions is not None:
        # The gap comes from the one helper a screen also reads, so the page and the screen cannot disagree.
        rounding_gap = printed_payslip_lines(item)["gap"]
        # Only a whole-pound rounding difference is absorbed: each printed row can be off by half a pound, so a larger
        # gap is a disagreement between the stored net and the lines, not rounding. 10 Dec 2026: a rounding gap
        # prints its line; anything bigger refuses the payslip, because a wrong page in an employee's hand cannot be
        # taken back while an error message to HR is corrected in a minute.
        if rounding_gap:
            gap_label = L("فرق التقريب")
            if rounding_gap > 0:
                earnings.append((gap_label, zh_of("فرق التقريب"), rounding_gap))
                gross = printed_total([amount for _, _, amount in earnings])
            else:
                deductions.append((gap_label, zh_of("فرق التقريب"), -rounding_gap))
                total_deductions = printed_total([entry[2] for entry in deductions])

    earn_head = [[head_label("المبلغ"), head_label("البند")] if rtl else [head_label("البند"), head_label("المبلغ")]]
    earn_body = money_rows(earnings)
    earn_total_row = _row(Paragraph(cell_(_fmt(gross)), amount_style), label("إجمالي المستحقات"))

    ded_head = [[head_label("المبلغ"), head_label("البند")] if rtl else [head_label("البند"), head_label("المبلغ")]]
    ded_body = money_rows(deductions) if deductions else []
    if not deductions and not blank:
        ded_body = [_row(Paragraph(cell_(_fmt(0)), amount_style), label("لا توجد خصومات"))]
    # Mo, 4 Dec 2026 22:41 (approved preview): the two tables are the same height. Both are padded to the same
    # number of rows with blank cells, never a zero that could read as an amount, and both totals sit at the
    # bottom so the rows line up across the page (unequal heights, thin empty lines).
    empty_row = [Paragraph(cell_(""), cell_style), Paragraph(cell_(""), cell_style)]
    body_rows = max(len(earn_body), len(ded_body))
    earn_body += [list(empty_row) for _ in range(body_rows - len(earn_body))]
    ded_body += [list(empty_row) for _ in range(body_rows - len(ded_body))]
    earn_rows = earn_head + earn_body + [earn_total_row]
    ded_rows = ded_head + ded_body + [_row(Paragraph(cell_(_fmt(total_deductions)), amount_style),
                                          label("إجمالي الخصومات"))]

    gap = 5 * mm
    panel_width = (available_width - gap) / 2

    # Every body row is the same height in both panels, so the padding rows read as rows and the two
    # panels line up row for row (unequal heights, thin empty lines).
    body_row_height = 9.5 * mm if bilingual else 8 * mm
    tall_row_height = 13 * mm if bilingual else 10 * mm

    # A bilingual label can wrap onto a second line while its Chinese paragraph is drawn in the same cell, so each
    # row is measured and the two panels share the tallest height for that row: nothing overlaps and the rows still
    # line up across the page ("خصم تأخير/انصراف مبكر" was printed over by its Chinese label).
    # The item column takes the wider share and the amount column the narrower one, in the document's own direction:
    # Arabic prints the amount on the left, so the item label must own the 62% share there too. With the shares the
    # wrong way round the Arabic label «الأساسي بعد التناسب» (119pt at 9.5) was squeezed into 93pt and wrapped to two
    # lines (item J). Row heights are still measured from the cells, so the rule is unchanged.
    cell_widths = ([panel_width * 0.38, panel_width * 0.62] if rtl
                   else [panel_width * 0.62, panel_width * 0.38])
    cell_padding = 7  # the 3.5pt top and bottom padding set below
    cell_side_padding = 7  # 3.5pt left and 3.5pt right: a cell wraps inside the column minus its own padding

    def _cell_height(cell, width):
        # Measured on the width the text actually gets, not the column's full width. Ignoring the 6-7pt of side
        # padding made a borderline label measure as one line and print over the row below (7 Dec 2026,
        # batch 50 item 9, L13 and L8).
        inner = max(width - cell_side_padding, 1)
        if isinstance(cell, (list, tuple)):
            return sum(part.wrap(inner, 100000)[1] for part in cell)
        return cell.wrap(inner, 100000)[1]

    def _row_needed(row):
        return max(_cell_height(cell, cell_widths[index]) for index, cell in enumerate(row)) + cell_padding

    def row_heights(rows):
        heights = []
        for index, row in enumerate(rows):
            if index == 0:
                base = 11 * mm if bilingual else 8 * mm
            elif index >= len(rows) - 2:
                base = tall_row_height
            else:
                base = body_row_height
            heights.append(max(base, _row_needed(row)))
        return heights

    earn_heights = row_heights(earn_rows[1:])
    ded_heights = row_heights(ded_rows[1:])
    shared_heights = [
        max(earn_heights[index] if index < len(earn_heights) else 0,
            ded_heights[index] if index < len(ded_heights) else 0)
        for index in range(max(len(earn_heights), len(ded_heights)))
    ]

    def panel(heading, rows, head_color, heights):
        title_row = [[head_label(heading), ""]]
        table = LongTable(title_row + rows, colWidths=cell_widths,
                          rowHeights=[11 * mm if bilingual else 8 * mm] + heights)
        table.setStyle(TableStyle([
            ("SPAN", (0, 0), (-1, 0)),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(head_color)),
            ("LINEBELOW", (0, 1), (-1, -2), 0.25, colors.HexColor(LINE)),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(LINE)),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F3EDE0")),
            ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor(head_color)),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]))
        return table

    earn_panel = panel("المستحقات", earn_rows[1:], GOLD_DARK, shared_heights)
    ded_panel = panel("الخصومات", ded_rows[1:], NAVY, shared_heights)
    # Left-to-right outer table: earnings land on the right, as in an Arabic page.
    outer = LongTable(
        [[ded_panel, "", earn_panel]] if rtl else [[earn_panel, "", ded_panel]],
        colWidths=[panel_width, gap, panel_width], hAlign="RIGHT" if rtl else "LEFT",
    )
    outer.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(Spacer(1, 4 * mm))
    story.append(outer)

    net_label_style = ParagraphStyle("PSNetLabel", parent=header_style, alignment=TA_RIGHT if rtl else TA_LEFT, fontSize=12, leading=15)
    net_value_style = ParagraphStyle("PSNetValue", parent=header_style, fontName=_pdf_font_name(),
                                     alignment=TA_LEFT if rtl else TA_RIGHT, fontSize=17, leading=21,
                                     textColor=colors.HexColor(INK))
    net_label_cell = Paragraph(cell_(L("صافي المستحق")), net_label_style)
    if bilingual and _L("صافي المستحق", "zh") != "صافي المستحق":
        net_label_cell = [net_label_cell, Paragraph(zh_cell(_L("صافي المستحق", "zh")), zh_net_style)]

    def line_label(text, style):
        """Arabic label with its Chinese line underneath, as every other row on the Arabic page has."""
        para = Paragraph(cell_(L(text)), style)
        if bilingual and _L(text, "zh") != text:
            return [para, Paragraph(zh_cell(_L(text, "zh")), zh_cell_style)]
        return para
    # The per-day basis behind the absence and lateness lines (leave-attendance rules:93 — daily rate = salary ÷ the month's actual days, 2 Dec 2026 00:09): the days the figure was priced
    # from, each with the rate in force on it and its weight. A month whose salary changed inside it prints the basis
    # it was charged on, instead of a single rate that never applied to the whole month. It prints as a compact note
    # under the two panels, one line per deduction, so the sheet stays the one page it has always been.
    day_detail = [] if blank else deduction_day_detail(item)
    if day_detail:
        detail_style = ParagraphStyle("PSDetail", parent=cell_style, fontSize=8, leading=10.5,
                                      textColor=colors.HexColor(INK))
        detail_head_style = ParagraphStyle("PSDetailHead", parent=cell_style, fontSize=8.5, leading=11,
                                           textColor=colors.HexColor(NAVY))
        story.append(Spacer(1, 2.5 * mm))
        head_cell = line_label("تفصيل الخصم اليومي", detail_head_style)
        story.extend(head_cell) if isinstance(head_cell, list) else story.append(head_cell)
        grouped: dict = {}
        for row in day_detail:
            grouped.setdefault(row["label"], []).append(row)
        # Every line carries its own divisor and the group's own result, so the note can be checked by hand: absence is
        # the rate in force on the day divided by the month's real days, lateness is that rate times the minutes over
        # (daily hours × 30 × 60). Both are the formulas the engine priced the month with, so the figure the reader
        # reaches is the figure printed beside the line (leave-attendance rules:93 — daily rate = salary ÷ the month's actual days, 2 Dec 2026 00:09).
        from app.payroll_math import absence_deduction_for_days, lateness_deduction_for_days

        for line_label_text, rows in grouped.items():
            if rows[0]["kind"] == "absence":
                days_in_month = monthrange(rows[0]["day"].year, rows[0]["day"].month)[1]
                basis = " · ".join(
                    f"{row['day'].strftime('%d/%m/%Y')} {_rate_text(row['rate'])} ÷ {days_in_month} × "
                    f"{_quantity_text(row['quantity'])}"
                    for row in rows
                )
                line_total = absence_deduction_for_days(
                    {row["day"]: row["rate"] * row["quantity"] for row in rows}, days_in_month)
            else:
                hours_text = _quantity_text(Decimal(str(item.daily_hours)))
                basis = " · ".join(
                    f"{row['day'].strftime('%d/%m/%Y')} {_rate_text(row['rate'])} × "
                    f"{_quantity_text(row['quantity'])} ÷ ({hours_text} × 30 × 60)"
                    for row in rows
                )
                line_total = lateness_deduction_for_days(
                    {(row["day"], "early" if row["kind"] == "early_leave" else "late"):
                     (row["rate"], int(row["quantity"])) for row in rows},
                    Decimal(str(item.daily_hours)))
            terms = basis.split(" · ")
            head_text = f"{L(line_label_text)}: "
            for index, text in enumerate(_detail_lines(head_text, terms, f"= {fmt_pounds(line_total)}",
                                                       font_name, detail_style.fontSize, available_width,
                                                       latin_font=arabic_font if language == "zh" else None)):
                if rtl:
                    # The label stays at the right of the line; the arithmetic is one left-to-right run beside it.
                    # An LRE/PDF pair, not the newer isolates: the bidi library the PDF cells run through refuses the
                    # isolate characters and the sheet stops printing.
                    text = (head_text + "\u202a" + text[len(head_text):] + "\u202c" if index == 0
                            else "\u202a" + text + "\u202c")
                story.append(Paragraph(cell_(text), detail_style))

    # Net never prints below zero: the shortfall is carried on its own line (see the words below). A blank payslip
    # has no amounts at all (Mo's blank-printing decision, 5 Dec 2026), so the subtraction must not run on None
    # (it raised TypeError and the blank payslip could not print at all).
    # The net printed is the stored net_pay - the amount that was actually paid - not a figure recomputed from the
    # printed lines (payroll rules:59 — totals equal the sum of the printed figures, 5 Dec 2026 09:43; final-review
    # choices:39): 6,002 on the payslip against 6,000.90 on the register and 6,001 on the card.
    printed_net = None if blank else max(_stored_net(item), Decimal("0"))
    net_table = LongTable(
        [_row(Paragraph(_fmt(printed_net), net_value_style), net_label_cell)],
        colWidths=[available_width * 0.45, available_width * 0.55], hAlign="RIGHT" if rtl else "LEFT",
    )
    net_value_column = 0 if rtl else 1
    net_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(GOLD)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        # The amount sits in its own framed cell, the same frame as the rows above.
        ("BACKGROUND", (net_value_column, 0), (net_value_column, 0), colors.white),
        ("BOX", (net_value_column, 0), (net_value_column, 0), 0.8, colors.HexColor(INK)),
    ]))
    # The carried line sits on a cream band, so its label prints in ink rather than the net band's white.
    carried_label_style = ParagraphStyle("PSCarriedLabel", parent=net_label_style, textColor=colors.HexColor(INK))
    # Decision 10: what this month could not deduct is shown as its own line, outside the net pay above.
    if Decimal(str(item.carried_out_amount or 0)):
        carried_line = LongTable(
            [_row(Paragraph(_fmt(item.carried_out_amount), net_value_style),
                  line_label("مديونية" if settled_by_debt else "مرحَّل إلى الشهر التالي", carried_label_style))],
            colWidths=[available_width * 0.45, available_width * 0.55], hAlign="RIGHT" if rtl else "LEFT",
        )
        carried_line.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F3EDE0")),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(GOLD_DARK)),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ]))
        story.append(Spacer(1, 2 * mm))
        story.append(carried_line)

    story.append(Spacer(1, 4 * mm))
    story.append(net_table)

    # Mo, 4 Dec 2026 (approved preview) and Muse's defect: the payslip prints what was paid and what is still due.
    paid_total, _stored_remaining, _payment_status = payment_totals
    # Mo, WhatsApp 6 Dec 2026 22:17–22:19: each printed total equals the sum of the printed lines. Paid prints in whole
    # pounds, and Remaining is the printed net minus that printed paid figure, never the stored net_pay, so the two
    # figures on the same page cannot disagree by a pound (final-review choices:39 — no piastres on any printed table,
    # one figure under one name, 6 Dec 2026 22:17–22:19): Net 6,002 against Remaining 6,001.
    # The stored net_pay itself is not changed.
    paid_printed = printed_pounds(paid_total)
    remaining_printed = printed_remaining(printed_net, paid_total)
    paid_rows = [_row(Paragraph(cell_(_fmt(paid_printed)), amount_style), label("المدفوع")),
                 _row(Paragraph(cell_(_fmt(remaining_printed)), amount_style), label("المتبقي"))]
    paid_table = LongTable(paid_rows, colWidths=[panel_width * 0.62, panel_width * 0.38],
                           hAlign="RIGHT" if rtl else "LEFT")
    paid_table.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(LINE)),
        ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor(LINE)),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F3EDE0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(Spacer(1, 2 * mm))
    story.append(paid_table)

    from app.salary_words import currency_words, currency_words_en
    if blank:
        words_text, words_zh = "", ""
    else:
        # The words follow the figure printed above them, the stored net_pay in whole pounds, exactly as the figure
        # cell prints it. They used to follow gross minus the printed lines, which is a different number whenever the
        # lines cannot absorb the rounding difference, so the words and the figure could disagree (reviewer3 H1 on
        # 438ce82). Net never prints below zero: a shortfall is carried on its own line, and currency_words refuses a
        # negative amount.
        words_amount = printed_pounds(printed_net if printed_net is not None else Decimal("0"))
        # The line below is the words themselves ("فقط ... لا غير" / the Chinese line), so the currency has to be
        # inside them: without it the sheet read «فقط ستة آلاف وسبعمائة لا غير» (the render, 10 Dec 2026).
        words_ar, words_zh = currency_words(words_amount)
        if language == "ar":
            words_text = f"فقط {words_ar}"
        elif language == "zh":
            words_text = words_zh
        else:
            words_text = "Only " + currency_words_en(words_amount)   # the line is the words themselves
    if words_text:
        story.append(Spacer(1, 1.5 * mm))
        story.append(Paragraph(cell_(words_text), keep_meta_style if (bilingual and words_zh) else meta_style))
    if bilingual and words_zh:
        # The same amount in Chinese, under the Arabic line (Mo's approved preview).
        story.append(Paragraph(zh_cell(words_zh), zh_meta_style))

    if item.note and not blank:
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(cell_(f"{L('ملاحظات:')} {item.note}"), cell_style))

    story.append(Spacer(1, 10 * mm))
    dots = "." * 16
    if bilingual:
        signature_text = "توقيع الموظف بالاستلام / 员工签收签名 :"
        date_text = "التاريخ / 日期 :"
    elif language == "zh":
        signature_text = "员工签收签名 :"
        date_text = "日期 :"
    else:
        signature_text = "Employee signature on receipt:"
        date_text = "Date:"
    lines_cell = zh_cell if bilingual else cell_
    lines_style = zh_meta_style if bilingual else meta_style  # the mixed line needs the CJK font under the Arabic runs
    # The direction follows the document language. English and Chinese: the line starts at the left
    # with the dots immediately after the text, one paragraph, and the dots use the Latin font so they print in the
    # Chinese document too. Arabic: the bidi pass reorders a mixed Arabic/Chinese run unpredictably, so the line is
    # built as fixed cells in the order the approved preview prints (dots, colon, Chinese, slash, Arabic at the right).
    # Signature and date rows: the label, then a colon, then the line, in the reading direction of the
    # document, both rows built the same way and aligned the same (the order was reversed).
    dots_style = ParagraphStyle("PSDots", parent=meta_style, fontName=_pdf_font_name(), fontSize=9, leading=12,
                                alignment=TA_LEFT)
    colon_style = ParagraphStyle("PSColon", parent=meta_style, fontName=_pdf_font_name(), fontSize=9, leading=12,
                                 alignment=TA_CENTER)
    # The signature block is one thing to sign: its two lines stay on the same page, never one line at the bottom of a
    # sheet and the date at the top of the next (reviewer on 36ce4781, through Instinct, 10 Dec 2026).
    from reportlab.platypus import KeepTogether

    signature_block = []
    for text_part in ("توقيع الموظف بالاستلام", "التاريخ"):
        name_cell = label(text_part)
        cells = [Paragraph(dots, dots_style), Paragraph(":", colon_style), name_cell]
        widths = [55 * mm, 4 * mm, 60 * mm]
        if not rtl:
            cells = [name_cell, Paragraph(":", colon_style), Paragraph(dots, dots_style)]
        line_table = LongTable([cells], colWidths=widths, hAlign="RIGHT" if rtl else "LEFT")
        line_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                        ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        signature_block.append(line_table)
        signature_block.append(Spacer(1, 2 * mm))
    story.append(KeepTogether(signature_block))

    def _cream_page(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(PAGE_BACKGROUND))
        canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
        canvas.restoreState()

    # Every page carries the hotel, the payslip title, the period and page x of y (batch 50 item 3):
    # a payslip that spilled had no footer and no page number at all.
    from app.report_builder import _NumberedCanvas
    footer_text = f"{HOTEL_NAME}{_TITLE_SEP}{L('قسيمة راتب')}{_TITLE_SEP}{period}"
    # The footer and the page number take the page's own font, not the Arabic/Latin one: a Chinese payslip printed
    # «□□□» where its footer named the document and the page («工资条», «至», «第 1 页，共 1 页») while the Chinese
    # body and the Chinese register footer printed correctly, so the font was there and this one call was not
    # passing it (10 Dec 2026).
    document.build(story, onFirstPage=_cream_page, onLaterPages=_cream_page,
                   canvasmaker=_NumberedCanvas.build(font_name, footer_text, language,
                                                     cell_ if language == "zh" else None, footer_y_mm=11,
                                                     header_text=footer_text))
    return output.getvalue()


def build_payslip_xlsx(run, item, payment_totals, generated_at, language: str = "ar",
                       settled_by_debt: bool = False) -> bytes:
    """The same payslip as the PDF, as an Excel workbook: same blocks, same order, same labels.

    ``payment_totals`` is the (paid, remaining, status) triple; paid and remaining print under the net row, as on
    the printed payslip.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    from app.allowance_catalog import total as allowance_total

    def L(text):
        return _L(text, language)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = L("قسيمة راتب")
    sheet.sheet_view.rightToLeft = language == "ar"
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="24415E")
    head_font = Font(bold=True, color="FFFFFF")
    total_fill = PatternFill("solid", fgColor="FDF6E4")
    money = "#,##0"

    sheet.append(["M.Y. Business Hotel"])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet.append([L("قسيمة راتب")])
    sheet["A2"].font = Font(bold=True, size=12)
    period = period_range(run)
    sheet.append([f"{L('الفترة:')} {period}"])
    sheet.append([])

    for label, value in (
        (L("كود الموظف"), item.employee_code_snapshot),
        (L("الموظف"), item_employee_name(item, language)),
        (L("القسم"), item_department(item, language)),
        (L("المسمى الوظيفي"), item_position(item, language)),
    ):
        sheet.append([label, value])
        sheet.cell(row=sheet.max_row, column=1).font = bold
    sheet.append([])

    def money_table(heading, pairs, total_label, total_value):
        sheet.append([heading])
        sheet.cell(row=sheet.max_row, column=1).font = Font(bold=True, color="FFFFFF")
        sheet.cell(row=sheet.max_row, column=1).fill = head_fill
        sheet.cell(row=sheet.max_row, column=2).fill = head_fill
        sheet.append([L("البند"), L("المبلغ")])
        for cell in sheet[sheet.max_row]:
            cell.font = head_font
            cell.fill = head_fill
            cell.alignment = Alignment(horizontal="center")
        for label, amount in pairs:
            sheet.append([label, float(printed_pounds(amount))])
            sheet.cell(row=sheet.max_row, column=1).alignment = Alignment(shrink_to_fit=True)
            sheet.cell(row=sheet.max_row, column=2).number_format = money
        sheet.append([total_label, float(printed_pounds(total_value))])
        for cell in sheet[sheet.max_row]:
            cell.font = bold
            cell.fill = total_fill
            cell.alignment = Alignment(shrink_to_fit=True)
        sheet.cell(row=sheet.max_row, column=2).number_format = money
        sheet.append([])

    earnings = [(L("الأساسي بعد التناسب"), item.base_salary)]
    for label, amount in [
        ("مكافأة حضور", item.attendance_bonus),
        ("مكافأة أداء", item.performance_bonus),
        ("مكافأة إشغال", item.occupancy_bonus),
        ("مكافآت أخرى", item.other_bonus),
        ("مكافآت الإجراءات", item.staff_reward_amount),
    ]:
        if not _zero(amount):
            earnings.append((L(label), amount))
    if not _zero(item.overtime_amount):
        hours_word = L("ساعة")
        if language == "en" and item.overtime_hours == 1 and hours_word == "hours":
            hours_word = "hour"
        earnings.append((f"{L('قيمة الوقت الإضافي')} {_count_unit(language, item.overtime_hours, hours_word, 'ساعتان')}",
                         item.overtime_amount))
    if allowance_total(item):
        earnings.append((L("البدلات"), allowance_total(item)))
    # Its own line inside the total, as the PDF prints it (rules item 1, 28 Nov 2026).
    if not _zero(item.leave_cash_amount):
        earnings.append((L("بدل رصيد الإجازات"), item.leave_cash_amount))
    gross = printed_total([amount for _, amount in earnings])
    deductions = deduction_lines(item, L, language)
    total_deductions = printed_total([amount for _, amount in deductions])
    # Same line as the PDF (Mo, 7 Dec 2026): the sheet adds up to the printed net, which stays the
    # stored amount that was paid. A carried row is checked on the same equation as the page, carry included, so the
    # workbook refuses a carried sheet whose lines cannot reach its own net exactly as the PDF does (14 Dec 2026).
    from app.print_amounts import rounding_gap as _row_gap
    rounding_gap = _row_gap(max(_stored_net(item), Decimal("0")), gross, total_deductions,
                            Decimal(str(item.carried_out_amount or 0)))
    allowance = Decimal(len(earnings) + len(deductions)) / 2
    if rounding_gap and abs(rounding_gap) > allowance:
        # The workbook refused nothing here while the PDF refused the page (10 Dec 2026): the same gap is the
        # same disagreement between the stored net and the lines, and one version of a payslip cannot be stricter
        # than the other.
        raise PayslipDoesNotAddUpError(gross, max(_stored_net(item), Decimal("0")), abs(rounding_gap))
    if rounding_gap:
        if rounding_gap > 0:
            earnings.append((L("فرق التقريب"), rounding_gap))
            gross = printed_total([amount for _, amount in earnings])
        else:
            deductions.append((L("فرق التقريب"), -rounding_gap))
            total_deductions = printed_total([amount for _, amount in deductions])
    money_table(L("المستحقات"), earnings, L("إجمالي المستحقات"), gross)
    money_table(L("الخصومات"), deductions or [(L("لا توجد خصومات"), 0)], L("إجمالي الخصومات"), total_deductions)

    # Net never prints below zero here either; the carried line below shows the shortfall, and
    # currency_words refuses a negative amount. The figure is the stored net_pay, printed in whole pounds exactly as
    # the PDF prints it: the cell used to carry the raw 6,500.50 under a whole-pound display format, so the sheet read
    # 6,501 while the words said "and fifty piastres" and Remaining came out 6,500.5 (reviewer3, 8 Dec 2026).
    if Decimal(str(item.carried_out_amount or 0)):
        # A leaver has no next month: the amount is a recorded debt, and the sheet says so (review D10, 9 Dec 2026).
        sheet.append([L("مديونية" if settled_by_debt else "مرحَّل إلى الشهر التالي"),
                      float(printed_pounds(item.carried_out_amount))])
        sheet.cell(row=sheet.max_row, column=2).number_format = money
    net = printed_pounds(max(_stored_net(item), Decimal("0")))
    sheet.append([L("صافي المستحق"), float(net)])
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True, size=12)
        cell.fill = PatternFill("solid", fgColor="B79A5B")
    sheet.cell(row=sheet.max_row, column=2).number_format = money
    paid_total, _stored_remaining, _payment_status = payment_totals
    # Same method as the PDF (final-review choices:41 — the net prints the amount actually paid (7 Dec 2026 11:30)): Remaining is the printed net minus the printed paid figure, never
    # the stored remainder, so the two versions of one payslip cannot print two different remainders.
    paid_printed = printed_pounds(paid_total)
    remaining_printed = printed_remaining(net, paid_total)
    for paid_label, paid_value in ((L("المدفوع"), paid_printed), (L("المتبقي"), remaining_printed)):
        sheet.append([paid_label, float(paid_value)])
        sheet.cell(row=sheet.max_row, column=2).number_format = money

    from app.salary_words import currency_words, currency_words_en
    # The words follow the figure in the net cell, the same whole-pound amount, exactly as on the PDF: the words used
    # to be built from gross minus the printed lines, which is a different number whenever the lines cannot absorb the
    # rounding difference (reviewer3 H1 on 438ce82).
    words_amount = net
    # Same line as the PDF: the words stand alone, so they name the currency (the render, 10 Dec 2026).
    words_ar, words_zh = currency_words(words_amount)
    if language == "ar":
        words_text = f"فقط {words_ar}"
    elif language == "zh":
        words_text = words_zh
    else:
        words_text = "Only " + currency_words_en(words_amount)   # the line is the words themselves
    sheet.append([words_text])
    if item.note:
        sheet.append([f"{L('ملاحظات:')} {item.note}"])
    sheet.append([])
    if language == "ar":
        signature_line = "توقيع الموظف بالاستلام / 员工签收签名 : " + "." * 16
        date_line = "التاريخ / 日期 : " + "." * 16
    elif language == "zh":
        signature_line = "员工签收签名 : " + "." * 16
        date_line = "日期 : " + "." * 16
    else:
        signature_line = "Employee signature on receipt: " + "." * 16
        date_line = "Date: " + "." * 16
    sheet.append([signature_line])
    sheet.append([date_line])

    sheet.column_dimensions["A"].width = 44
    sheet.column_dimensions["B"].width = 40
    # A wide value column kept every figure at its far edge, away from its label; values now sit on the label side
    #Cells that set their own alignment keep it.
    value_alignment = Alignment(horizontal="right" if language == "ar" else "left", vertical="center")
    for row_cells in sheet.iter_rows(min_row=1, max_row=sheet.max_row, min_col=2, max_col=2):
        for value_cell in row_cells:
            if value_cell.value is not None and value_cell.alignment.horizontal is None:
                value_cell.alignment = value_alignment
    from app.print_layout import place_xlsx_logo
    # Logo in A1 beside the hotel name; the payslip stays one portrait page as it was.
    place_xlsx_logo(sheet, title_row_logo=True, title_rows="1:1", orientation="portrait")
    output = BytesIO()
    neutralize_formula_cells(workbook)  # typed names/positions are text, never formulas (device sync can carry any text)
    workbook.save(output)
    return output.getvalue()
