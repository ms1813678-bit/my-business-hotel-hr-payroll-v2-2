"""Per-employee payslip (قسيمة راتب) as a printable one-page PDF."""
from __future__ import annotations

from decimal import Decimal
from io import BytesIO

from app.localized_names import item_department, item_employee_name, item_position
from app.report_builder import _L, _NumberedCanvas, _fmt_number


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
    """A count with its unit. Arabic prints the dual for two without the digit (Mo through Main, 5 Dec 2026)."""
    if language == "ar" and count == 2:
        return f"({dual})"
    return f"({_fmt_number(count)} {unit})"


def _zero(value) -> bool:
    return value is None or float(value) == 0.0


def deduction_lines(item, L, language: str = "ar") -> list:
    """The payslip's deduction lines as (label, amount), cancelled lines included at zero and marked.

    A cancelled line stays visible, with its reason in the audit log, so the listed lines always add up to the
    net: gross minus these amounts is what the employee is paid. Same helper as the engine
    (payroll_workflow.deduction_line_amounts), so no total can disagree with it.
    """
    from app.payroll_workflow import cancelled_deduction_columns, deduction_line_amounts
    effective = deduction_line_amounts(item)
    cancelled = cancelled_deduction_columns(item)
    cancelled_mark = f" ({L('ملغى')})"
    lines = []
    if not _zero(item.absence_deduction) or "absence_deduction" in cancelled:
        day_word = L("يوم")
        if language == "en" and item.absence_days == 1 and day_word == "days":
            # English inflects; Arabic and Chinese forms already fit count 1.
            day_word = "day"
        mark = cancelled_mark if "absence_deduction" in cancelled else ""
        lines.append((
            f"{L('خصم الغياب')} {_count_unit(language, item.absence_days, day_word, 'يومان')}{mark}",
            effective["absence_deduction"],
        ))
    for label, column in [
        ("خصم تأخير/انصراف مبكر", "lateness_deduction"),
        ("حصة التأمين", "insurance_share"),
        ("الضرائب", "taxes"),
        ("خصومات أخرى", "other_deductions"),
        ("خصم السلف", "advance_deduction"),
        ("خصم الجزاءات", "staff_sanction_amount"),
        ("مرحّل من الشهر السابق", "carried_in_deduction"),
    ]:
        if not _zero(getattr(item, column)) or column in cancelled:
            mark = cancelled_mark if column in cancelled else ""
            lines.append((f"{L(label)}{mark}", effective[column]))
    return lines


def build_payslip_pdf(run, item, payment_totals, generated_at, language: str = "ar") -> bytes:
    """Render one employee's payroll item as an A4 portrait payslip.

    ``payment_totals`` is the (paid, remaining, status) triple from
    payroll_workflow.payment_totals. All labels are authored in Arabic and
    translated through the i18n catalogs via ``_L``.
    """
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

    base_styles = getSampleStyleSheet()
    title_style = ParagraphStyle("PSTitle", parent=base_styles["Title"], fontName=font_name, fontSize=16, leading=20, alignment=TA_CENTER, spaceAfter=2 * mm)
    meta_style = ParagraphStyle("PSMeta", parent=base_styles["BodyText"], fontName=font_name, fontSize=9, leading=12, alignment=TA_CENTER)
    cell_style = ParagraphStyle("PSCell", parent=base_styles["BodyText"], fontName=font_name, fontSize=9.5, leading=12.5, alignment=TA_RIGHT, wordWrap=None)  # word-level wrap in all languages: CJK char-wrap splits pre-shaped Arabic mid-word; overlong CJK runs still split via splitLongWords
    header_style = ParagraphStyle("PSHeader", parent=cell_style, fontSize=10, leading=13, alignment=TA_CENTER, textColor=colors.white)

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

    period = f"{run.period_start.strftime('%d/%m/%Y')} {L('إلى')} {run.period_end.strftime('%d/%m/%Y')}"
    from app.print_layout import pdf_logo

    hotel_style = ParagraphStyle("PSHotel", parent=meta_style, fontName=_pdf_font_name(), fontSize=14, leading=18, textColor=colors.HexColor(INK))
    story = pdf_logo("CENTER") + [
        Paragraph(HOTEL_NAME, hotel_style),
        Spacer(1, 1.5 * mm),
        HRFlowable(width="100%", thickness=1.2, color=colors.HexColor(GOLD), spaceBefore=0, spaceAfter=3 * mm),
        Paragraph(cell_(L("قسيمة راتب")), title_style),
        # Mo, 4 Dec 2026 22:41 (approved preview): the header carries the period and no pay-date line.
        Paragraph(cell_(f"{L('الفترة:')} {period}"), meta_style),
        Spacer(1, 3 * mm),
    ]

    info_rows = [
        [L("كود الموظف"), item.employee_code_snapshot, L("الموظف"), item_employee_name(item, language)],
        [L("القسم"), item_department(item, language), L("المسمى الوظيفي"), item_position(item, language)],
    ]
    info_table = LongTable(
        [[Paragraph(cell_(str(value)), cell_style) for value in row] for row in info_rows],
        colWidths=[available_width * 0.18, available_width * 0.32, available_width * 0.18, available_width * 0.32],
        hAlign="RIGHT",
    )
    info_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor(LINE)),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F3EDE0")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F3EDE0")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(info_table)

    def money_rows(pairs):
        return [[Paragraph(cell_(label), cell_style), Paragraph(cell_(_fmt_number(amount)), cell_style)] for label, amount in pairs]

    earnings = [(L("الأساسي"), item.base_salary)]
    for label, amount in [
        ("مكافأة حضور", item.attendance_bonus),
        ("مكافأة أداء", item.performance_bonus),
        ("مكافأة إشغال", item.occupancy_bonus),
        ("مكافآت أخرى", item.other_bonus),
        ("مكافآت الإجراءات", item.staff_reward_amount),
        ("بدل رصيد الإجازات", item.leave_cash_amount),
    ]:
        if not _zero(amount):
            earnings.append((L(label), amount))
    if not _zero(item.overtime_amount):
        hours_word = L("ساعة")
        if language == "en" and item.overtime_hours == 1 and hours_word == "hours":
            # English inflects; Arabic and Chinese forms already fit count 1.
            hours_word = "hour"
        earnings.append((f"{L('قيمة الوقت الإضافي')} {_count_unit(language, item.overtime_hours, hours_word, 'ساعتان')}", item.overtime_amount))
    from app.allowance_catalog import total as allowance_total
    if allowance_total(item):
        earnings.append((L("البدلات"), allowance_total(item)))
    gross = sum((Decimal(str(amount)) for _, amount in earnings), Decimal(0))

    earn_rows = [[Paragraph(cell_(L("البند")), header_style), Paragraph(cell_(L("المبلغ")), header_style)]]
    earn_rows += money_rows(earnings)
    earn_rows.append([Paragraph(cell_(L("إجمالي المستحقات")), cell_style), Paragraph(cell_(_fmt_number(gross)), cell_style)])

    deductions = deduction_lines(item, L, language)
    total_deductions = sum((Decimal(str(amount)) for _, amount in deductions), Decimal(0))

    ded_rows = [[Paragraph(cell_(L("البند")), header_style), Paragraph(cell_(L("المبلغ")), header_style)]]
    if deductions:
        ded_rows += money_rows(deductions)
    else:
        ded_rows.append([Paragraph(cell_(L("لا توجد خصومات")), cell_style), Paragraph(cell_(_fmt_number(0)), cell_style)])
    # Mo, 4 Dec 2026 22:41 (approved preview): the deductions table is the same height as the earnings table, with one
    # empty row. The empty rows are blank cells, never a zero that could read as an amount.
    empty_row = [Paragraph(cell_(""), cell_style), Paragraph(cell_(""), cell_style)]
    while len(ded_rows) < len(earn_rows) + 1:
        ded_rows.append(list(empty_row))
    ded_rows.append([Paragraph(cell_(L("إجمالي الخصومات")), cell_style), Paragraph(cell_(_fmt_number(total_deductions)), cell_style)])

    gap = 5 * mm
    panel_width = (available_width - gap) / 2

    def panel(heading, rows, head_color):
        title_row = [[Paragraph(cell_(heading), header_style), ""]]
        table = LongTable(title_row + rows, colWidths=[panel_width * 0.62, panel_width * 0.38])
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

    earn_panel = panel(L("المستحقات"), earn_rows[1:], GOLD_DARK)
    ded_panel = panel(L("الخصومات"), ded_rows[1:], NAVY)
    # Left-to-right outer table: earnings land on the right, as in an Arabic page.
    outer = LongTable([[ded_panel, "", earn_panel]], colWidths=[panel_width, gap, panel_width], hAlign="RIGHT")
    outer.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(Spacer(1, 4 * mm))
    story.append(outer)

    net_label_style = ParagraphStyle("PSNetLabel", parent=header_style, alignment=TA_RIGHT, fontSize=12, leading=15)
    net_value_style = ParagraphStyle("PSNetValue", parent=header_style, fontName=_pdf_font_name(), alignment=TA_LEFT, fontSize=17, leading=21)
    net_table = LongTable(
        [[Paragraph(_fmt_number(item.net_pay), net_value_style), Paragraph(cell_(L("صافي المستحق")), net_label_style)]],
        colWidths=[available_width * 0.45, available_width * 0.55], hAlign="RIGHT",
    )
    net_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(GOLD)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    # Decision 10: what this month could not deduct is shown as its own line, outside the net pay above.
    if Decimal(str(item.carried_out_amount or 0)):
        carried_line = LongTable(
            [[Paragraph(_fmt_number(item.carried_out_amount), net_value_style),
              Paragraph(cell_(L("مرحَّل إلى الشهر التالي")), net_label_style)]],
            colWidths=[available_width * 0.45, available_width * 0.55], hAlign="RIGHT",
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

    from app.salary_words import currency_words, currency_words_en
    net = Decimal(str(item.net_pay)).quantize(Decimal("0.01"))
    words_ar, words_zh = currency_words(net)
    if language == "ar":
        words_text = f"فقط {words_ar}"
    elif language == "zh":
        words_text = words_zh
    else:
        words_text = "Only " + currency_words_en(net)
    story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph(cell_(words_text), meta_style))

    if item.note:
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(cell_(f"{L('ملاحظات:')} {item.note}"), cell_style))

    story.append(Spacer(1, 12 * mm))
    signature_table = LongTable(
        [[Paragraph(cell_(L("توقيع الموظف بالاستلام: ........................")), meta_style)]],
        colWidths=[available_width * 0.5], hAlign="RIGHT",
    )
    signature_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    story.append(signature_table)

    footer_text = f"M.Y. Business Hotel — {L('استُخرج في:')} {generated_at.strftime('%d/%m/%Y %H:%M')}"
    def _cream_page(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(PAGE_BACKGROUND))
        canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
        canvas.restoreState()

    document.build(story, onFirstPage=_cream_page, onLaterPages=_cream_page, canvasmaker=_NumberedCanvas.build(font_name, footer_text, language, cell_ if language == "zh" else None))
    return output.getvalue()


def build_payslip_xlsx(run, item, payment_totals, generated_at, language: str = "ar") -> bytes:
    """The same payslip as the PDF, as an Excel workbook: same blocks, same order, same labels.

    ``payment_totals`` is accepted for symmetry with :func:`build_payslip_pdf`; the
    payslip itself does not print the payment state, so it is not repeated here.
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
    money = "#,##0.00"

    sheet.append(["M.Y. Business Hotel"])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet.append([L("قسيمة راتب")])
    sheet["A2"].font = Font(bold=True, size=12)
    period = f"{run.period_start.strftime('%d/%m/%Y')} {L('إلى')} {run.period_end.strftime('%d/%m/%Y')}"
    sheet.append([f"{L('الفترة:')} {period}"])
    sheet.append([])

    for left, left_value, right, right_value in (
        (L("كود الموظف"), item.employee_code_snapshot, L("الموظف"), item_employee_name(item, language)),
        (L("القسم"), item_department(item, language), L("المسمى الوظيفي"), item_position(item, language)),
    ):
        sheet.append([left, left_value, right, right_value])
        sheet.cell(row=sheet.max_row, column=1).font = bold
        sheet.cell(row=sheet.max_row, column=3).font = bold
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
            sheet.append([label, float(amount)])
            sheet.cell(row=sheet.max_row, column=2).number_format = money
        sheet.append([total_label, float(total_value)])
        for cell in sheet[sheet.max_row]:
            cell.font = bold
            cell.fill = total_fill
        sheet.cell(row=sheet.max_row, column=2).number_format = money
        sheet.append([])

    earnings = [(L("الأساسي"), item.base_salary)]
    for label, amount in [
        ("مكافأة حضور", item.attendance_bonus),
        ("مكافأة أداء", item.performance_bonus),
        ("مكافأة إشغال", item.occupancy_bonus),
        ("مكافآت أخرى", item.other_bonus),
        ("مكافآت الإجراءات", item.staff_reward_amount),
        ("بدل رصيد الإجازات", item.leave_cash_amount),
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
    gross = sum((Decimal(str(amount)) for _, amount in earnings), Decimal(0))
    money_table(L("المستحقات"), earnings, L("إجمالي المستحقات"), gross)

    deductions = deduction_lines(item, L, language)
    total_deductions = sum((Decimal(str(amount)) for _, amount in deductions), Decimal(0))
    money_table(L("الخصومات"), deductions or [(L("لا توجد خصومات"), 0)], L("إجمالي الخصومات"), total_deductions)

    sheet.append([L("صافي المستحق"), float(item.net_pay)])
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True, size=12)
        cell.fill = PatternFill("solid", fgColor="B79A5B")
    sheet.cell(row=sheet.max_row, column=2).number_format = money
    if Decimal(str(item.carried_out_amount or 0)):
        sheet.append([L("مرحَّل إلى الشهر التالي"), float(item.carried_out_amount)])
        sheet.cell(row=sheet.max_row, column=2).number_format = money

    from app.salary_words import currency_words, currency_words_en
    net = Decimal(str(item.net_pay)).quantize(Decimal("0.01"))
    words_ar, words_zh = currency_words(net)
    if language == "ar":
        words_text = f"فقط {words_ar}"
    elif language == "zh":
        words_text = words_zh
    else:
        words_text = "Only " + currency_words_en(net)
    sheet.append([words_text])
    if item.note:
        sheet.append([f"{L('ملاحظات:')} {item.note}"])
    sheet.append([])
    sheet.append([L("توقيع الموظف بالاستلام: ........................")])
    sheet.append([])
    sheet.append([f"M.Y. Business Hotel — {L('استُخرج في:')} {generated_at.strftime('%d/%m/%Y %H:%M')}"])

    sheet.column_dimensions["A"].width = 42
    sheet.column_dimensions["B"].width = 18
    sheet.column_dimensions["C"].width = 22
    sheet.column_dimensions["D"].width = 30
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
