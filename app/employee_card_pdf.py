"""Employee card (بطاقة الموظف) as a real one-page print document.

Layout is the owner's pick (formal file-cover, design 2) in the cream/gold palette: double gold
frame, photo box, labelled field tables, section bands, a blank change-log area for hand notes,
and three signature lines. Hotel name and logo only; no address, phone or registration lines.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.xlsx_safety import neutralize_formula_cells
from app.print_amounts import fmt_pounds
from app.models import AttendanceDailyRecord, Branch, Employee, LeaveType, PayrollItem, PayrollRun
from app.localized_names import branch_name, department_name, employee_name, employee_position
from app.report_builder import _L

CREAM = "#FAF8F4"
PAGE_BACKGROUND = "#FFFFFF"   # Mo, 4 Dec 2026 22:40: printed and exported pages are white, to save ink
GOLD = "#B79A5B"
GOLD_DARK = "#8A7340"
INK = "#1C2430"
LINE = "#E5DEC9"
SOFT = "#F3EDE0"
HOTEL_NAME = "M.Y. Business Hotel"
PHOTO_DIR = Path("var") / "employee_photos"

TEXT = {
    "title": ("بطاقة بيانات موظف", "Employee Card", "员工信息卡"),
    "photo": ("صورة الموظف", "Employee photo", "员工照片"),
    "name": ("الاسم", "Name", "姓名"),
    "code": ("الكود الوظيفي", "Employee code", "员工编号"),
    "status": ("الحالة", "Status", "状态"),
    "department": ("القسم", "Department", "部门"),
    "position": ("الوظيفة", "Position", "职位"),
    "hire": ("تاريخ التعيين", "Hire date", "入职日期"),
    "years": ("سنوات الخدمة", "Years of service", "服务年限"),
    "branch": ("الفرع", "Branch", "分支"),
    "fingerprint": ("رقم البصمة", "Fingerprint no.", "指纹编号"),
    "sec_finance": ("البيانات المالية", "Financial data", "财务信息"),
    "basic": ("الراتب الأساسي", "Basic salary", "基本工资"),
    "daily_hours": ("ساعات العمل اليومية", "Daily work hours", "每日工作小时"),
    "last_net": ("آخر صافي راتب", "Latest net pay", "最近实发工资"),
    "pay_month": ("شهر الصرف", "Pay month", "发薪月份"),
    "sec_leave": ("الإجازات والحضور", "Leave and attendance", "休假与出勤"),
    "leave_balance": ("رصيد الإجازات", "Leave balance", "休假余额"),
    "attendance": ("حضور الشهر الحالي", "Attendance this month", "本月出勤"),
    "days": ("يوم", "days", "天"),
    "sec_log": ("سجل التغييرات", "Change log", "变更记录"),
    "log_date": ("التاريخ", "Date", "日期"),
    "log_field": ("البيان", "Item", "项目"),
    "log_old": ("من", "From", "原值"),
    "log_new": ("إلى", "To", "新值"),
    "log_none": ("لا توجد تغييرات مسجلة.", "No changes recorded.", "暂无变更记录。"),
    "log_more": ("آخر {n} تغييرات فقط. السجل الكامل في النظام.", "Latest {n} changes only. Full log is in the system.", "仅显示最近 {n} 项变更。完整记录见系统。"),
    "log_more_one": ("آخر تغيير واحد فقط. السجل الكامل في النظام.", "Latest 1 change only. Full log is in the system.", "仅显示最近 1 项变更。完整记录见系统。"),
    "log_more_two": ("آخر تغييرين فقط. السجل الكامل في النظام.", "Latest 2 changes only. Full log is in the system.", "仅显示最近 2 项变更。完整记录见系统。"),
    "sig_employee": ("توقيع الموظف", "Employee signature", "员工签名"),
    "sig_hr": ("مدير الموارد البشرية", "HR Manager", "人力资源经理"),
    "sig_approval": ("اعتماد المدير", "Manager approval", "经理批准"),
    "currency": ("ج.م", "EGP", "埃及镑"),
    "active": ("نشط", "Active", "在职"),
    "inactive": ("غير نشط", "Inactive", "离职"),
}
_IDX = {"ar": 0, "en": 1, "zh": 2}


def _today() -> date:
    from app.open_month import today_cairo

    return today_cairo()


def card_figures(db: Session, employee: Employee, include_payroll: bool) -> dict:
    """The same figures the on-screen card tiles use, for one employee."""
    today = _today()
    month_start = today.replace(day=1)
    total, present = db.execute(
        select(func.count(), func.coalesce(func.sum(case((AttendanceDailyRecord.worked_minutes > 0, 1), else_=0)), 0))
        .where(
            AttendanceDailyRecord.employee_id == employee.id,
            AttendanceDailyRecord.work_date >= month_start,
            AttendanceDailyRecord.work_date <= today,
            AttendanceDailyRecord.status == "approved",
        )
    ).one()
    leave_balance = Decimal("0")
    if db.scalars(select(LeaveType).limit(1)).first() is not None:
        from app.leave_exact_amount import display_days, exact_sum
        from app.leave_expiry_balance import expiry_aware_grouped_balances

        # The pass marks the grants that are due before the card is drawn. Whether the card shows the balance with or
        # without those exclusions is still open: this call is expiry_aware, so the sentence that used to say "the card
        # prints the raw ledger" disagreed with the code, and its attribution had no source.
        # source: none - behaviour inherited from 7c1d0a1e.
        grouped = expiry_aware_grouped_balances(db, employee_ids=[employee.id])["grouped"]
        leave_balance = display_days(exact_sum(v for (owner, _kind), v in grouped.items() if owner == employee.id))
    latest = None
    if include_payroll:
        latest = db.execute(
            select(PayrollItem, PayrollRun)
            .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
            .where(PayrollItem.employee_id == employee.id)
            # "Latest net pay" means a net that was actually paid: a draft or reopened run's figure is a proposal, and
            # the card printed it beside a month as if it had been paid (reviewer, 9 Dec 2026). The same statuses the
            # reports treat as payroll evidence.
            .where(PayrollRun.status.in_(("approved", "closed")))
            .order_by(PayrollRun.period_start.desc(), PayrollRun.id.desc())
            .limit(1)
        ).first()
    return {
        "att_total": int(total or 0),
        "att_present": int(present or 0),
        "leave_balance": leave_balance,
        "service_years": round((today - employee.hire_date).days / 365.25, 1) if employee.hire_date else None,
        "net_pay": latest[0].net_pay if latest else None,
        "net_month": latest[1].period_start if latest else None,
        "branch": (db.get(Branch, employee.branch_id).name if employee.branch_id and db.get(Branch, employee.branch_id) else None),
    }


_LOG_FIELDS = {
    "full_name": ("الاسم", "Name", "姓名"),
    "national_id": ("الرقم القومي", "National ID", "身份证号"),
    "phone": ("الهاتف", "Phone", "电话"),
    "address": ("العنوان", "Address", "地址"),
    "position": ("المسمى الوظيفي", "Job title", "职位"),
    "department_id": ("القسم", "Department", "部门"),
    "branch_id": ("الفرع", "Branch", "分支"),
    "basic_salary": ("الراتب الأساسي", "Basic salary", "基本工资"),
    "status": ("الحالة", "Status", "状态"),
    "hire_date": ("تاريخ التعيين", "Hire date", "入职日期"),
    "daily_hours": ("ساعات العمل اليومية", "Daily work hours", "每日工作小时"),
    "fingerprint_id": ("رقم البصمة", "Fingerprint no.", "指纹编号"),
    "full_name_latin": ("الاسم (لاتيني)", "Name (Latin)", "姓名（拉丁字母）"),
    "position_en": ("المسمى الوظيفي (إنجليزي)", "Job title (English)", "职位（英文）"),
    "position_zh": ("المسمى الوظيفي (صيني)", "Job title (Chinese)", "职位（中文）"),
    "nationality": ("الجنسية", "Nationality", "国籍"),
    # The card's change log printed these four as raw column names (reviewer, 9 Dec 2026, CARD-1).
    "previous_service_years": ("سنوات خدمة سابقة", "Previous service years", "此前服务年限"),
    "previous_service_as_of": ("تاريخ الاحتساب", "Previous service as of", "此前服务计算日期"),
    "disability_category": ("فئة الإعاقة", "Disability category", "残疾类别"),
    "hazardous_work": ("أعمال خطرة", "Hazardous work", "危险作业"),
    "passport_number": ("رقم الباسبور", "Passport no.", "护照号"),
    "probation_start_date": ("بداية فترة الاختبار", "Probation start", "试用期开始"),
    "probation_end_date": ("نهاية فترة الاختبار", "Probation end", "试用期结束"),
}
_LOG_LIMIT = 8


def _log_more_text(T, printed: int) -> str:
    """The approved "only the latest N" sentence in the grammatical form for the count printed.

    The ladder can settle on 1 or 2 rows, where "آخر 1 تغييرات" and "Latest 1 changes" are wrong; the wording is the
    same approved sentence, only inflected. Chinese takes the count unchanged at every value.
    """
    if printed == 1:
        return T("log_more_one")
    if printed == 2:
        return T("log_more_two")
    return T("log_more").format(n=printed)


def _log_label(field_name: str, language: str) -> str:
    """The change log's field label, never a raw database column name.

    A field outside the known list printed its column name ("probation_end_date") on a document the employee reads
    (batch 50 item 17, L14). The app already names these fields on its audit screens, so that
    vocabulary is used first, in the sheet's language; only a field it does not name either is printed as words.
    """
    known = _LOG_FIELDS.get(field_name)
    if known:
        return known[_IDX.get(language, 0)]
    from app.audit_display import detail_label
    from app.validation_labels import FIELD_LABELS_AR
    arabic = FIELD_LABELS_AR.get(field_name)
    if arabic:
        return detail_label(arabic, language)
    return field_name.replace("_", " ")


def _log_value(db, field, value):
    if value in (None, ""):
        return "—"
    if field == "department_id":
        from app.models import Department
        row = db.get(Department, int(value)) if str(value).isdigit() else None
        return row.name if row else str(value)
    if field == "branch_id":
        from app.models import Branch
        row = db.get(Branch, int(value)) if str(value).isdigit() else None
        return row.name if row else str(value)
    return str(value)


def _change_log_rows(db, employee):
    """(total, newest rows) for the change log, read once for every attempt at fitting the card on one page.

    The card is one page, so the fit is found by rendering and counting pages. Each attempt used to read the log and
    its lookups again, so a card that needed seven attempts ran the same queries seven times (reviewer, 9 Dec 2026,
    CARD-3).
    """
    from sqlalchemy import select
    from app.models import EmployeeChange

    total = db.scalar(select(func.count()).select_from(EmployeeChange).where(EmployeeChange.employee_id == employee.id)) or 0
    rows = list(db.scalars(
        select(EmployeeChange).where(EmployeeChange.employee_id == employee.id)
        .order_by(EmployeeChange.effective_date.desc(), EmployeeChange.id.desc()).limit(_LOG_LIMIT)
    ))
    return total, rows


def _change_log_table(db, employee, T, cell_, key_style, val_style, width, language, limit=_LOG_LIMIT,
                      log_rows=None):
    """Auto-filled from employee_changes (newest first). `limit` rows print; the rest are named in one line.

    The card is one page (Mo, 7 Dec 2026), so the caller lowers `limit` until the card fits rather than
    letting the table run onto a second page.
    """
    from reportlab.lib import colors
    from reportlab.platypus import LongTable, TableStyle
    from app.reports import _cell_paragraph as Paragraph

    idx = _IDX.get(language, 0)
    total, available = _change_log_rows(db, employee) if log_rows is None else log_rows
    rows = available[:limit]
    head = [T("log_date"), T("log_field"), T("log_old"), T("log_new")]
    data = [[Paragraph(cell_(h), key_style) for h in reversed(head)]]
    for r in rows:
        label = _log_label(r.field_name, language)
        cells = [r.effective_date.strftime("%d/%m/%Y"), label, _log_value(db, r.field_name, r.old_value), _log_value(db, r.field_name, r.new_value)]
        data.append([Paragraph(cell_(c), val_style) for c in reversed(cells)])
    if total == 0:
        data.append([Paragraph(cell_(T("log_none")), val_style), "", "", ""])
    if total > len(rows):
        data.append([Paragraph(cell_(_log_more_text(T, len(rows))), key_style), "", "", ""])
    widths = [width * 0.30, width * 0.30, width * 0.22, width * 0.18]
    tbl = LongTable(data, colWidths=widths)
    style = [("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor(LINE)), ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor(LINE)),
             ("BACKGROUND", (0, 0), (-1, -1), colors.white), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    if not rows:
        style.append(("SPAN", (0, 1), (-1, 1)))
    if total > len(rows):
        style.append(("SPAN", (0, len(data) - 1), (-1, len(data) - 1)))
    tbl.setStyle(TableStyle(style))
    return tbl


def _photo_file(employee: Employee) -> Path | None:
    if not employee.photo_path:
        return None
    name = Path(employee.photo_path).name
    if name != employee.photo_path:
        return None
    path = PHOTO_DIR / name
    try:
        path.resolve().relative_to(PHOTO_DIR.resolve())
    except ValueError:
        return None
    return path if path.is_file() else None


def build_employee_card_pdf(db: Session, employee: Employee, generated_at, language: str = "ar",
                            include_payroll: bool = False, settle_sink: dict | None = None) -> bytes:
    from app.reports import note_document_start

    note_document_start()
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Image, KeepTogether, LongTable, SimpleDocTemplate, Spacer, TableStyle

    from app.print_layout import pdf_logo
    from app.report_builder import _AR_MONTHS, _NumberedCanvas
    from app.reports import _cell_paragraph as Paragraph
    from app.reports import _pdf_cell, _pdf_font_name

    idx = _IDX.get(language, 0)

    def T(key):
        return TEXT[key][idx]

    arabic_font = _pdf_font_name()
    if language == "zh":
        from app.reports import _pdf_cell_cjk, _pdf_cjk_font_name
        font_name = _pdf_cjk_font_name()

        def cell_(value):
            return _pdf_cell_cjk(value, arabic_font)
    else:
        font_name = arabic_font
        cell_ = _pdf_cell

    figures = card_figures(db, employee, include_payroll)
    base = getSampleStyleSheet()["BodyText"]
    key_style = ParagraphStyle("ECKey", parent=base, fontName=font_name, fontSize=9, leading=12, alignment=TA_RIGHT, textColor=colors.HexColor(GOLD_DARK), wordWrap=None)
    val_style = ParagraphStyle("ECVal", parent=key_style, textColor=colors.HexColor(INK), fontSize=10, leading=13)
    band_style = ParagraphStyle("ECBand", parent=key_style, textColor=colors.white, fontSize=10, leading=13)
    title_style = ParagraphStyle("ECTitle", parent=key_style, fontSize=17, leading=22, alignment=TA_CENTER, textColor=colors.HexColor(INK))
    hotel_style = ParagraphStyle("ECHotel", parent=key_style, fontName=arabic_font, alignment=TA_LEFT, textColor=colors.HexColor(INK))
    sig_style = ParagraphStyle("ECSig", parent=key_style, alignment=TA_CENTER, textColor=colors.HexColor(INK))

    page = A4
    margin = 17 * mm
    width = page[0] - 2 * margin

    def rev(row):
        return list(reversed(row))

    def kv_table(rows, cols=2):
        """rows: list of [(key, value), ...] with `cols` pairs each; first pair sits on the right."""
        data = []
        for row in rows:
            flat = []
            for key, value in row:
                flat += [Paragraph(cell_(key), key_style), Paragraph(cell_(str(value)), val_style)]
            data.append(rev(flat))
        table = LongTable(data, colWidths=rev([width * 0.19, width * 0.31] * cols if cols == 2 else [width * 0.2, width * 0.8]))
        table.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(LINE)),
            ("BACKGROUND", (0, 0), (-1, -1), colors.white),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        return table

    def band(text):
        table = LongTable([[Paragraph(cell_(text), band_style)]], colWidths=[width])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(GOLD_DARK)),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return table

    status = T("active") if employee.status == "active" else T("inactive")
    years = "—" if figures["service_years"] is None else figures["service_years"]
    info_rows = [
        [(T("name"), employee_name(employee, language))],
        [(T("code"), employee.code), (T("status"), status)],
        [(T("department"), department_name(employee.department, language)), (T("position"), employee_position(employee, language))],
        [(T("hire"), employee.hire_date.strftime("%d/%m/%Y") if employee.hire_date else "—"), (T("years"), years)],
        [(T("branch"), (branch_name(db.get(Branch, employee.branch_id), language) if employee.branch_id and db.get(Branch, employee.branch_id) else "—")), (T("fingerprint"), employee.fingerprint_id or "—")],
    ]

    # Name row spans the full block: key + wide value.
    photo_w = 36 * mm
    info_w = width - photo_w
    data = []
    for row in info_rows:
        if len(row) == 1:
            key, value = row[0]
            data.append([Paragraph(cell_(str(value)), val_style), "", "", Paragraph(cell_(key), key_style)])
        else:
            flat = []
            for key, value in row:
                flat += [Paragraph(cell_(key), key_style), Paragraph(cell_(str(value)), val_style)]
            data.append(rev(flat))
    info_table = LongTable(data, colWidths=rev([info_w * 0.2, info_w * 0.3, info_w * 0.2, info_w * 0.3]))
    info_table.setStyle(TableStyle([
        ("SPAN", (0, 0), (2, 0)),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(LINE)),
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    # The name row spans three drawn columns (reversed layout: value cell is index 2, key is 3).
    photo = _photo_file(employee)
    if photo is not None:
        from reportlab.lib.utils import ImageReader
        w_px, h_px = ImageReader(str(photo)).getSize()
        box_w, box_h = photo_w - 6 * mm, 42 * mm
        scale = min(box_w / w_px, box_h / h_px)
        photo_cell = Image(str(photo), width=w_px * scale, height=h_px * scale)
    else:
        photo_cell = Paragraph(cell_(T("photo")), ParagraphStyle("ECPh", parent=key_style, alignment=TA_CENTER, textColor=colors.HexColor("#A79F88")))
    photo_table = LongTable([[photo_cell]], colWidths=[photo_w], rowHeights=[46 * mm])
    photo_table.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(GOLD)),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
    ]))
    top = LongTable([[info_table, photo_table]], colWidths=[info_w, photo_w])
    top.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))

    logo = pdf_logo("RIGHT", height_mm=14)
    header = LongTable(
        [[Paragraph(HOTEL_NAME, hotel_style), Paragraph(cell_(T("title")), title_style), logo[0] if logo else ""]],
        colWidths=[width * 0.28, width * 0.44, width * 0.28],
    )
    header.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))

    def story_for(log_limit, log_rows):
        cur = T("currency")
        story = [header, HRFlowable(width="100%", thickness=1.2, color=colors.HexColor(GOLD), spaceBefore=2 * mm, spaceAfter=4 * mm), top, Spacer(1, 4 * mm)]

        if include_payroll:
            net = "—" if figures["net_pay"] is None else f"{fmt_pounds(figures['net_pay'])} {cur}"
            month = "—"
            if figures["net_month"] is not None:
                month = _L(f"{_AR_MONTHS[figures['net_month'].month - 1]} {figures['net_month'].year}", language)
            story += [
                band(T("sec_finance")),
                kv_table([
                    [(T("basic"), f"{fmt_pounds(employee.basic_salary)} {cur}"), (T("daily_hours"), str(getattr(employee, 'daily_hours', '') or '—'))],
                    [(T("last_net"), net), (T("pay_month"), month)],
                ]),
                Spacer(1, 4 * mm),
            ]
        balance = figures["leave_balance"]
        story += [
            band(T("sec_leave")),
            kv_table([[
                (T("leave_balance"), f"{Decimal(str(balance)):g} {T('days')}"),
                (T("attendance"), f"{figures['att_present']} / {figures['att_total']} {T('days')}"),
            ]]),
            Spacer(1, 4 * mm),
            band(T("sec_log")),
        ]
        story += [_change_log_table(db, employee, T, cell_, key_style, val_style, width, language, limit=log_limit,
                                    log_rows=log_rows), Spacer(1, 6 * mm)]

        gap = 10 * mm
        cell_w = (width - 2 * gap) / 3
        labels = [T("sig_employee"), T("sig_hr"), T("sig_approval")]
        sig = LongTable(
            [[Paragraph(cell_(labels[2]), sig_style), "", Paragraph(cell_(labels[1]), sig_style), "", Paragraph(cell_(labels[0]), sig_style)]],
            colWidths=[cell_w, gap, cell_w, gap, cell_w],
        )
        sig.setStyle(TableStyle([
            *[("LINEABOVE", (c, 0), (c, 0), 0.6, colors.HexColor("#8A94A3")) for c in (0, 2, 4)],
            ("TOPPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(KeepTogether([sig]))
        return story

    def frame(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(PAGE_BACKGROUND))
        canvas.rect(0, 0, page[0], page[1], stroke=0, fill=1)
        canvas.setStrokeColor(colors.HexColor(GOLD))
        canvas.setLineWidth(1.4)
        canvas.rect(9 * mm, 13 * mm, page[0] - 18 * mm, page[1] - 22 * mm, stroke=1, fill=0)
        canvas.setLineWidth(0.5)
        canvas.rect(11 * mm, 15 * mm, page[0] - 22 * mm, page[1] - 26 * mm, stroke=1, fill=0)
        canvas.restoreState()

    footer_text = f"{HOTEL_NAME} — {_L('استُخرج في:', language)} {generated_at.strftime('%d/%m/%Y %H:%M')}"
    # The card is printed one page, but a card that grows past one page must still name itself on the later sheets.
    header_text = f"{HOTEL_NAME} — {T('title')} — {employee.code}"
    from app.reports import build_document

    def render(log_limit, log_rows):
        buffer = BytesIO()
        doc = SimpleDocTemplate(
            buffer, pagesize=page, rightMargin=margin, leftMargin=margin, topMargin=margin, bottomMargin=20 * mm,
            title=f"{T('title')} {employee.code}", author="M.Y. Business Hotel HR System",
        )
        sink = {}
        build_document(
            doc, story_for(log_limit, log_rows), onFirstPage=frame, onLaterPages=frame,
            canvasmaker=_NumberedCanvas.build(font_name, footer_text, language, cell_ if language == "zh" else None,
                                              header_text=header_text,
                                              pages_sink=sink),
        )
        return buffer.getvalue(), sink.get("pages", 1)

    # Mo, 7 Dec 2026: the card is ONE page, «صفحه واحده». This supersedes the earlier reading that let a
    # long change log print a second page. The log gives up rows before the page does, and the approved sentence
    # already says only the latest N print and the full log stays in the system. Fonts keep the sizes the other forms
    # use (9pt keys, 10pt values); nothing shrinks to force the fit.
    # The ladder stops at one row: at zero the log printed "no changes recorded" and "latest 0 changes only" on a card
    # whose employee does have changes (reviewer3, 7 Dec 2026). One row always fits; if it ever does not, the card
    # comes back two pages and that has to be reported, never returned quietly.
    # The log is read once and the fit is found by bisection: the widest log that still prints one page. One row always
    # fits, so the search never needs the seven-step walk down the ladder that rendered the whole card seven times
    # (reviewer, 9 Dec 2026, CARD-3).
    log_rows = _change_log_rows(db, employee)
    pdf, page_count = render(_LOG_LIMIT, log_rows)
    if page_count == 1:
        if settle_sink is not None:
            settle_sink["log_limit"] = _LOG_LIMIT
        return pdf
    best_pdf, best_limit = None, None
    low, high = 1, _LOG_LIMIT - 1
    while low <= high:
        middle = (low + high) // 2
        candidate, pages = render(middle, log_rows)
        if pages == 1:
            best_pdf, best_limit = candidate, middle
            low = middle + 1
        else:
            high = middle - 1
    if best_pdf is None:
        best_pdf, best_limit = render(1, log_rows)[0], 1
    if settle_sink is not None:
        settle_sink["log_limit"] = best_limit
    return best_pdf


def build_employee_card_xlsx(db: Session, employee: Employee, generated_at, language: str = "ar",
                             include_payroll: bool = False) -> bytes:
    """The same employee card as the PDF, as an Excel workbook: same blocks, same order, same figures.

    The change-log block keeps the PDF's limit and its note, so an exported copy cannot look like
    the whole history when it is only the newest entries.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    from app.report_builder import _AR_MONTHS

    idx = _IDX.get(language, 0)

    def T(key):
        return TEXT[key][idx]

    def L(text):
        return _L(text, language)

    figures = card_figures(db, employee, include_payroll)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = T("title")
    sheet.sheet_view.rightToLeft = language == "ar"
    bold = Font(bold=True)
    band_fill = PatternFill("solid", fgColor="8A7340")
    band_font = Font(bold=True, color="FFFFFF")
    key_font = Font(bold=True, color="8A7340")

    sheet.append([HOTEL_NAME])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet.append([T("title")])
    sheet["A2"].font = Font(bold=True, size=12)
    sheet.append([])

    def kv(key, value):
        sheet.append([key, value])
        sheet.cell(row=sheet.max_row, column=1).font = key_font
        sheet.cell(row=sheet.max_row, column=2).alignment = Alignment(horizontal="right" if language == "ar" else "left")

    status = T("active") if employee.status == "active" else T("inactive")
    years = "—" if figures["service_years"] is None else figures["service_years"]
    kv(T("name"), employee_name(employee, language))
    kv(T("code"), employee.code)
    kv(T("status"), status)
    kv(T("department"), department_name(employee.department, language))
    kv(T("position"), employee_position(employee, language))
    kv(T("hire"), employee.hire_date.strftime("%d/%m/%Y") if employee.hire_date else "—")
    kv(T("years"), years)
    branch = db.get(Branch, employee.branch_id) if employee.branch_id else None
    kv(T("branch"), branch_name(branch, language) if branch else "—")
    kv(T("fingerprint"), employee.fingerprint_id or "—")
    sheet.append([])

    def band(text):
        sheet.append([text])
        cell = sheet.cell(row=sheet.max_row, column=1)
        cell.font = band_font
        cell.fill = band_fill
        sheet.cell(row=sheet.max_row, column=2).fill = band_fill

    cur = T("currency")
    if include_payroll:
        band(T("sec_finance"))
        net = "—" if figures["net_pay"] is None else f"{fmt_pounds(figures['net_pay'])} {cur}"
        month = "—"
        if figures["net_month"] is not None:
            month = _L(f"{_AR_MONTHS[figures['net_month'].month - 1]} {figures['net_month'].year}", language)
        kv(T("basic"), f"{fmt_pounds(employee.basic_salary)} {cur}")
        kv(T("daily_hours"), str(getattr(employee, "daily_hours", "") or "—"))
        kv(T("last_net"), net)
        kv(T("pay_month"), month)
        sheet.append([])

    band(T("sec_leave"))
    balance = figures["leave_balance"]
    kv(T("leave_balance"), f"{Decimal(str(balance)):g} {T('days')}")
    kv(T("attendance"), f"{figures['att_present']} / {figures['att_total']} {T('days')}")
    sheet.append([])

    band(T("sec_log"))
    from app.models import EmployeeChange
    # The Excel card prints exactly the rows the PDF card settled on, so two copies of one employee cannot show
    # different numbers of changes (reviewer3, 7 Dec 2026).
    settled: dict = {}
    build_employee_card_pdf(db, employee, generated_at, language=language, include_payroll=include_payroll,
                            settle_sink=settled)
    log_limit = settled.get("log_limit", _LOG_LIMIT)
    total = db.scalar(select(func.count()).select_from(EmployeeChange).where(EmployeeChange.employee_id == employee.id)) or 0
    rows = list(db.scalars(
        select(EmployeeChange).where(EmployeeChange.employee_id == employee.id)
        .order_by(EmployeeChange.effective_date.desc(), EmployeeChange.id.desc()).limit(log_limit)
    ))
    sheet.append([T("log_date"), T("log_field"), T("log_old"), T("log_new")])
    for cell in sheet[sheet.max_row]:
        cell.font = bold
    for record in rows:
        label = _LOG_FIELDS.get(record.field_name, (record.field_name,) * 3)[idx]
        sheet.append([
            record.effective_date.strftime("%d/%m/%Y"),
            label,
            _log_value(db, record.field_name, record.old_value),
            _log_value(db, record.field_name, record.new_value),
        ])
    if total == 0:
        sheet.append([T("log_none")])
    if total > len(rows):
        sheet.append([_log_more_text(T, len(rows))])
    sheet.append([])
    sheet.append([T("sig_employee"), "", T("sig_hr"), "", T("sig_approval")])
    for cell in sheet[sheet.max_row]:
        if cell.value:
            cell.font = bold
    sheet.append([])
    sheet.append([HOTEL_NAME])
    sheet.append([L("استُخرج في:"), generated_at.strftime("%d/%m/%Y %H:%M")])

    sheet.column_dimensions["A"].width = 26
    sheet.column_dimensions["B"].width = 34
    sheet.column_dimensions["C"].width = 22
    sheet.column_dimensions["D"].width = 22
    # The approval signature sits in E; without a width it took the default and clipped
    # "Manager approval" / "اعتماد المدير".
    sheet.column_dimensions["E"].width = 22
    from app.print_layout import place_xlsx_logo
    # Logo in A1 beside the hotel name; the card keeps its portrait pages.
    place_xlsx_logo(sheet, title_row_logo=True, title_rows="1:1", orientation="portrait")
    output = BytesIO()
    neutralize_formula_cells(workbook)  # typed names/positions are text, never formulas (device sync can carry any text)
    workbook.save(output)
    return output.getvalue()
