"""Salary advance request form (طلب سلفة): blank or filled from one recorded advance request.

Pure data plus one read-only loader. Printing never creates, approves or changes an advance, its status, the 15 to 22
request window, the cap or any payroll value. Layout comes from app/form_layout.py (the approved mockup).
The Chinese labels are PROVISIONAL (writer's text) until Mo checks them.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.form_layout import (ApprovalsSection, BoxSection, Choice, Field, FormDoc, GridSection, Label, PlanSection)

BLANK_LINE = "______"

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_SCALES = ((10 ** 9, "billion"), (10 ** 6, "million"), (10 ** 3, "thousand"))


def _below_thousand(n: int) -> str:
    parts = []
    if n >= 100:
        parts.append(_ONES[n // 100] + " hundred")
        n %= 100
        if n:
            parts.append("and")   # one hundred and one, the construction the hotel writes (Main, 10 Dec 2026)
    if n >= 20:
        parts.append(_TENS[n // 10] + (("-" + _ONES[n % 10]) if n % 10 else ""))
    elif n or not parts:
        parts.append(_ONES[n])
    return " ".join(parts)


def amount_words_en(amount) -> str:
    """Exact amount in English words, e.g. 1,250.50 -> 'One thousand two hundred fifty Egyptian pounds and 50 piastres only'."""
    amount = Decimal(amount)
    if not amount.is_finite() or amount < 0 or amount > Decimal("9999999999.99") or amount != amount.quantize(Decimal(".01")):
        raise ValueError("Exact nonnegative currency amount required.")
    pounds, cents = divmod(int(amount * 100), 100)
    parts = []
    rest = pounds
    for size, name in _SCALES:
        if rest >= size:
            parts.append(_below_thousand(rest // size) + " " + name)
            rest %= size
    if rest or not parts:
        parts.append(_below_thousand(rest))
    text = " ".join(parts)
    text = text[0].upper() + text[1:] + (" Egyptian pound" if pounds == 1 else " Egyptian pounds")
    if cents:
        text += f" and {cents:02d} piastres"
    return text + " only"


@dataclass(frozen=True)
class AdvanceFormData:
    request_id: int
    request_date: date
    employee_name: str
    employee_code: str
    department: str
    position: str
    hire_date: date | None
    amount: Decimal
    basic_salary: Decimal
    outstanding: Decimal
    reason: str
    advance_type: str  # "regular" or "installment"
    installment_amounts: tuple[Decimal, ...] = ()
    first_month: date | None = None
    last_month: date | None = None


_EN_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _d(value: date | None, english: bool = False) -> str:
    """A printed date: dd/mm/yyyy, or 05 Dec 2026 on the English sheet so 05/12 cannot be read as 12 May
    (Main, 5 Dec 2026 18:45, on Mo's word that the date format is not part of the approved design)."""
    if not value:
        return ""
    if english:
        return f"{value.day:02d} {_EN_MONTHS[value.month - 1]} {value.year}"
    return value.strftime("%d/%m/%Y")


def _m(value: date | None) -> str:
    return value.strftime("%m/%Y") if value else ""


def _money(value: Decimal | None) -> str:
    # Printed money: whole pounds, no piastres (Mo, WhatsApp 6 Dec 2026 22:17–22:19; applied to this form on 6 Dec, item 2).
    from app.print_amounts import fmt_pounds
    return fmt_pounds(value) if value is not None else ""


def printed_installments(amounts: tuple[Decimal, ...], principal: Decimal | None = None) -> tuple[Decimal, ...]:
    """The installments as the form prints them: whole pounds, and the last one takes the rounding difference so
    the printed installments add up to the printed principal.

    Mo, WhatsApp 6 Dec 2026 22:17–22:19: printed money carries no piastres. A 333.34 / 333.33 / 333.33 plan printed
    "333 / 333" and no longer reached the 1,000 the employee is borrowing, on the sheet he signs. Rounding each
    installment on its own is what breaks the sum, so the last one absorbs the difference instead. The stored
    installments are not changed.
    """
    from app.print_amounts import printed_pounds
    if not amounts:
        return ()
    printed = [printed_pounds(amount) for amount in amounts]
    target = printed_pounds(principal if principal is not None else sum(amounts, Decimal(0)))
    printed[-1] += target - sum(printed, Decimal(0))
    return tuple(printed)


def _monthly(amounts: tuple[Decimal, ...], principal: Decimal | None = None) -> str:
    if not amounts:
        return ""
    shown = printed_installments(amounts, principal)
    first, last = shown[0], shown[-1]
    return _money(first) if first == last else f"{_money(first)} / {_money(last)}"


def build_advance_form(data: AdvanceFormData | None, language: str) -> FormDoc:
    """The sheet for one request, or the empty sheet when data is None."""
    filled = data is not None
    kind_ar = language in ("ar", "zh")
    english = language == "en"

    def words():
        if not filled:
            return ()
        from app.print_amounts import printed_pounds
        from app.salary_words import currency_words
        # The words follow the figure printed beside them. The sheet prints whole pounds (Mo, WhatsApp 6 Dec 2026 22:17–22:19), so the
        # words are read off that same whole amount: they used to come from the stored amount, and 1,000.50 printed
        # 1,001 beside "and 50 piastres" (batch 50 item 1).
        printed = printed_pounds(data.amount)
        if kind_ar:
            ar, zh = currency_words(printed)
            return (ar, zh)
        return (amount_words_en(printed),)

    def v(value):
        return (value,) if filled and value not in (None, "") else ()

    employee = GridSection(Label("بيانات الموظف", "员工信息", "Employee Details"), (
        (Field(Label("اسم الموظف", "员工姓名", "Employee name"), v(data and data.employee_name)),
         Field(Label("الرقم الوظيفي", "工号", "Employee ID"), v(data and data.employee_code))),
        (Field(Label("القسم", "部门", "Department"), v(data and data.department)),
         Field(Label("المسمى الوظيفي", "职位", "Job title"), v(data and data.position))),
        (Field(Label("تاريخ الطلب", "申请日期", "Request date"), v(data and _d(data.request_date, english))),
         Field(Label("تاريخ التعيين", "入职日期", "Hire date"), v(data and _d(data.hire_date, english)))),
    ))
    amount = GridSection(Label("المبلغ المطلوب", "申请金额", "Requested Amount"), (
        (Field(Label("المبلغ المطلوب (ج.م)", "申请金额(埃镑)", "Amount requested (EGP)"), v(data and _money(data.amount))),
         Field(Label("المبلغ بالحروف", "大写金额", "Amount in words"), words())),
        (Field(Label("الراتب الأساسي", "基本工资", "Basic salary"), v(data and _money(data.basic_salary))),
         Field(Label("رصيد السلف القائمة", "未还预支余额", "Outstanding advance balance"), v(data and _money(data.outstanding)))),
    ))
    reason = BoxSection(Label("سبب السلفة", "预支原因", "Reason for Advance"), v(data and data.reason), 26)
    one_time = filled and data.advance_type == "regular"
    monthly = filled and data.advance_type == "installment"
    plan = PlanSection(
        Label("خطة السداد", "还款计划", "Repayment Plan"),
        (Choice(Label("خصم دفعة واحدة من راتب الشهر", "从当月工资一次性扣除", "Single deduction from this month's salary"), one_time),
         Choice(Label("أقساط شهرية", "按月分期扣除", "Monthly installments"), monthly)),
        ((Field(Label("عدد الأقساط (أشهر)", "分期月数", "Number of installments (months)"),
                v(data and (str(len(data.installment_amounts)) if data.installment_amounts else ""))),
          Field(Label("قيمة القسط الشهري (ج.م)", "每期金额(埃镑)", "Monthly installment (EGP)"),
                v(data and _monthly(data.installment_amounts, data.amount)))),
         (Field(Label("شهر بداية الخصم", "开始扣款月份", "First deduction month"), v(data and _m(data.first_month))),
          Field(Label("شهر نهاية الخصم", "结束扣款月份", "Last deduction month"), v(data and _m(data.last_month))))),
    )
    approvals = ApprovalsSection(Label("الاعتمادات", "审批", "Approvals"), (
        Label("الموظف", "员工", "Employee"), Label("المدير المباشر", "直属经理", "Direct Manager"),
        Label("الموارد البشرية", "人力资源", "Human Resources"), Label("المالية", "财务", "Finance")))
    return FormDoc(
        title=Label("طلب سلفة", "预支工资申请表", "Salary Advance Request"),
        number_line=Label("رقم الطلب:", "", "Request no.:"),
        number=str(data.request_id) if filled else BLANK_LINE,
        date_label=Label("التاريخ:", "", "Date:"),
        date=_d(data.request_date, english) if filled else "___ / ___ / ______",
        sections=(employee, amount, reason, plan, approvals),
    )


def load_advance_form_data(db, request_id: int, language: str) -> AdvanceFormData | None:
    """Read one recorded request with the employee names for the sheet's language. None when it does not exist."""
    from sqlalchemy import select

    from app.localized_names import department_name, employee_name, employee_position
    from app.models import AdvanceInstallment, AdvanceRequest, Employee, EmployeeServicePeriod

    request = db.get(AdvanceRequest, request_id)
    if request is None:
        return None
    employee = db.get(Employee, request.employee_id)
    if employee is None:
        return None
    start = db.scalar(select(EmployeeServicePeriod.start_date).where(
        EmployeeServicePeriod.employee_id == employee.id, EmployeeServicePeriod.end_date.is_(None))
        .order_by(EmployeeServicePeriod.start_date.desc()).limit(1)) or employee.hire_date
    rows = db.execute(select(AdvanceInstallment.amount, AdvanceInstallment.payroll_month)
                      .where(AdvanceInstallment.advance_request_id == request.id,
                             AdvanceInstallment.status.not_in(("cancelled", "reversed")))
                      .order_by(AdvanceInstallment.installment_number)).all()
    return AdvanceFormData(
        request_id=request.id, request_date=request.request_date,
        employee_name=employee_name(employee, language), employee_code=employee.code,
        department=department_name(employee.department, language) if employee.department else "",
        position=employee_position(employee, language), hire_date=start,
        amount=Decimal(request.amount), basic_salary=Decimal(request.salary_basis),
        outstanding=outstanding_balance(db, employee.id, request.id), reason=request.reason,
        advance_type=request.advance_type,
        installment_amounts=tuple(Decimal(r[0]) for r in rows),
        first_month=rows[0][1] if rows else None, last_month=rows[-1][1] if rows else None,
    )


def outstanding_balance(db, employee_id: int, exclude_request_id: int) -> Decimal:
    """Same definition as the advances screen: pending, approved and paid requests minus applied installments.
    The request being printed is left out."""
    from sqlalchemy import func, select

    from app.models import AdvanceInstallment, AdvanceRequest

    total = Decimal("0.00")
    requests = db.execute(select(AdvanceRequest.id, AdvanceRequest.amount).where(
        AdvanceRequest.employee_id == employee_id, AdvanceRequest.id != exclude_request_id,
        AdvanceRequest.status.in_(("pending", "approved", "paid")))).all()
    for request_id, amount in requests:
        applied = db.scalar(select(func.coalesce(func.sum(AdvanceInstallment.amount), 0)).where(
            AdvanceInstallment.advance_request_id == request_id, AdvanceInstallment.status == "applied"))
        total += max(Decimal("0.00"), Decimal(amount) - Decimal(str(applied or 0)))
    return total
