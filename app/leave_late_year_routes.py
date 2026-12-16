# ruff: noqa: B008
"""Read-only late-year new-hire annual preservation display. No settlement or posting."""
from calendar import monthrange
from datetime import date
from decimal import Decimal
from fractions import Fraction
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from app.db import SessionLocal
from app.refusal_messages import owner_message
from app.open_month import today_cairo
from app.dependencies import require_staff_write
from app.leave_day_calculations import employed_dates
from app.leave_exact_amount import display_days
from app.leave_late_year_preservation import describe_late_year_annual
from app.leave_month_preview import preview_month_balances
from app.leave_year_policy import YearPolicies
from app.leave_read_model import register_evidence_summary
from app.localized_names import employee_name
from app.config import settings
from app.leave_tier_preview import annual_tier_preview
from app.insurance_entry_service import load_entries
from app.leave_preview_segments import DEVICE_HISTORY_UNAVAILABLE, effective_device_role, preview_month_segments
from app.models import (AbsenceDayWeight, AdminAccount, Employee, EmployeeServicePeriod, LeaveBalanceTransaction,
    LeaveHoliday, LeaveRegisterEntry, LeaveType)


def _next_month(day):
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


# How many employees this preview reads in one page. It says so on the page when there are more.
LATE_YEAR_PREVIEW_LIMIT = 500


def late_year_router(templates):
    router = APIRouter()

    @router.get('/leave/late-year-preservation')
    def page(request: Request, year: str | None = None,
             admin: AdminAccount = Depends(require_staff_write)):
        try:
            today = today_cairo()
            if year:
                import re
                if re.fullmatch('[0-9]{4}', year) is None:
                    raise ValueError('Explicit four-digit year required.')
                earning_year = int(year)
            else:
                earning_year = today.year - 1
            if earning_year < 2000 or earning_year > 2100:
                raise ValueError('Representable earning year required.')
            # The descriptor refuses evaluation before Dec 31 of the earning year.
            not_ready = today < date(earning_year, 12, 31)
            rows = []
            employees_total = 0
            with SessionLocal() as db, db.no_autoflush:
                if not not_ready:
                    year_policies = YearPolicies(db, request, admin)
                    annual = db.scalars(select(LeaveType).where(LeaveType.tracks_balance.is_(True),
                        LeaveType.code == 'annual')).first()
                    # The preview reads a bounded page of employees, and says so when there are more: a silent cut
                    # at 500 showed a short list that looked like the whole year (16 Dec 2026).
                    matching_employees = select(Employee).where(
                        Employee.hire_date >= date(earning_year, 1, 1),
                        Employee.hire_date <= date(earning_year, 12, 31))
                    employees_total = db.scalar(select(func.count()).select_from(matching_employees.subquery())) or 0
                    employees = db.scalars(matching_employees.order_by(Employee.code)
                                           .limit(LATE_YEAR_PREVIEW_LIMIT)).all()
                    for employee in employees:
                        row = dict(code=employee.code, name=employee_name(employee, getattr(request.state, 'language', 'ar') or 'ar'),
                            hire=employee.hire_date.strftime('%d/%m/%Y'), blocked=False)
                        try:
                            if annual is None:
                                raise ValueError('Actual annual leave type required.')
                            periods = db.scalars(select(EmployeeServicePeriod).where(
                                EmployeeServicePeriod.employee_id == employee.id)).all()
                            spans = [(p.start_date, p.end_date) for p in periods]
                            hire = employee.hire_date
                            # Earned annual: exact sum of monthly accrual over employed
                            # months of the earning year, zero-opening (accrual only).
                            earned = Decimal(0)
                            cursor = date(earning_year, 1, 1)
                            while cursor <= date(earning_year, 12, 31):
                                end = date(cursor.year, cursor.month,
                                    monthrange(cursor.year, cursor.month)[1])
                                employed = frozenset(employed_dates(cursor, end, spans))
                                if employed:
                                    evidence = register_evidence_summary(db, employee.id, cursor, end)
                                    sick = set(db.scalars(select(LeaveRegisterEntry.work_date).where(
                                        LeaveRegisterEntry.employee_id == employee.id,
                                        LeaveRegisterEntry.work_date >= cursor,
                                        LeaveRegisterEntry.work_date <= end,
                                        LeaveRegisterEntry.code == 'S')).all())
                                    holidays = set(db.scalars(select(LeaveHoliday.holiday_date).where(
                                        LeaveHoliday.holiday_date >= cursor,
                                        LeaveHoliday.holiday_date <= end)).all())
                                    unpaid = set(db.scalars(select(LeaveRegisterEntry.work_date).where(
                                        LeaveRegisterEntry.employee_id == employee.id,
                                        LeaveRegisterEntry.work_date >= cursor,
                                        LeaveRegisterEntry.work_date <= end,
                                        LeaveRegisterEntry.code == 'U')).all())
                                    # Same day-exact tier code as the month earning. A secondary device has no
                                    # insurance history and cannot know the posted months: no figure there.
                                    shown = preview_month_segments(employee=dict(hire_date=hire,
                                        birth_date=employee.birth_date,
                                        prior_insurance_years=employee.prior_insurance_years,
                                        insurance_years_entered_on=employee.insurance_years_entered_on,
                                        # Article 124: the flag travels to the segments, or this screen prints one tier
                                        # while the posting earns another (reviewer, 9 Dec 2026).
                                        disability_category=bool(employee.disability_category),
                                        hazardous_work=bool(employee.hazardous_work)),
                                        entries=load_entries(db, employee.id), month=cursor, policy=year_policies.for_year(cursor.year),
                                        device_role=effective_device_role(settings))
                                    if shown.reason == DEVICE_HISTORY_UNAVAILABLE:
                                        row['note'] = ('غير متاح على هذا الجهاز: سجل سنوات التأمينات على الجهاز الرئيسي.'
                                            ' راجع الجهاز الرئيسي')
                                        raise ValueError(shown.reason)
                                    # The tier comes from the one function that knows every category, never from the
                                    # first run of the segments (reviewer, 9 Dec 2026).
                                    service_year = max(1, cursor.year - hire.year
                                        - ((cursor.month, 1) < (hire.month, hire.day)) + 1)
                                    age = None
                                    if employee.birth_date is not None:
                                        b = employee.birth_date
                                        age = cursor.year - b.year - (
                                            (cursor.month, 1) < (b.month, b.day))
                                    tier = annual_tier_preview(service_year=service_year,
                                        age_years=age, insured_years=employee.prior_insurance_years,
                                        policy=year_policies.for_year(cursor.year),
                                        previous_service_years=employee.previous_service_years or 0,
                                        # Article 124: the 45-day category for a person with a disability.
                                        disability=bool(employee.disability_category))
                                    # shown.segments is None means unresolved age/insurance evidence: the provisional
                                    # tier keeps its visible warning badge, exactly as before.
                                    result = preview_month_balances(evidence=evidence,
                                        annual_tier=tier.tier, month_start=cursor,
                                        employed=employed, holidays=holidays, sick_dates=sick,
                                        opening_weekly=Decimal(0), opening_holiday=Decimal(0),
                                        opening_annual=Decimal(0), policy=year_policies.for_year(cursor.year),
                                        annual_segments=shown.segments, unpaid_dates=unpaid,
                                        heavy_dates=frozenset(db.scalars(select(AbsenceDayWeight.work_date).where(
                                            AbsenceDayWeight.employee_id == employee.id,
                                            AbsenceDayWeight.work_date >= cursor,
                                            AbsenceDayWeight.work_date <= end)).all()))
                                    earned += result.annual_accrued
                                cursor = _next_month(cursor)
                            # Used: net annual ledger usage explicitly attributed to this
                            # earning year. Unattributed usage breaks confirmation.
                            ledger = db.scalars(select(LeaveBalanceTransaction).where(
                                LeaveBalanceTransaction.employee_id == employee.id,
                                LeaveBalanceTransaction.leave_type_id == annual.id)).all()
                            # Only rows this employee's own receipts prove may lower a year. A row that names an
                            # earning year without a proof is not usage HR may be shown as a number.
                            from app.leave_ledger_provenance import proven_ledger_ids
                            proven = proven_ledger_ids(db, employee.id, annual.id)
                            attributed = Fraction(0)
                            attribution_confirmed = True
                            for entry in ledger:
                                amount = (Fraction(entry.exact_numerator, entry.exact_denominator)
                                    if entry.days_delta is None else Fraction(entry.days_delta))
                                if entry.earning_year is None:
                                    if entry.transaction_type in ('leave_use', 'leave_reversal',
                                            'adjustment'):
                                        attribution_confirmed = False
                                    continue
                                # An exact adjustment that names its earning year is money out of that year just
                                # as a confirmed leave is, but only when it is a debit: the month-earning credits
                                # are adjustments too, and counting those as usage turned the year's own earning
                                # into a negative balance and blanked the preserved remainder (review D7, 9 Dec 2026).
                                is_usage = (entry.transaction_type in ('leave_use', 'leave_reversal')
                                    or (entry.transaction_type == 'adjustment' and amount < 0))
                                if entry.earning_year == earning_year and is_usage:
                                    if entry.id in proven:
                                        attributed += amount
                                    else:
                                        attribution_confirmed = False
                            used = -attributed
                            if used < 0:
                                attribution_confirmed = False
                                used = Fraction(0)
                            # First full calendar month employment evidence.
                            first_month = hire if hire.day == 1 else _next_month(hire)
                            fm_end = date(first_month.year, first_month.month,
                                monthrange(first_month.year, first_month.month)[1])
                            if not spans:
                                full_month = None
                            else:
                                fm_days = set(employed_dates(first_month, fm_end, spans))
                                full_month = len(fm_days) == (fm_end - first_month).days + 1
                            result = describe_late_year_annual(employee_id=employee.id,
                                hire_date=hire, earning_year=earning_year, earned_annual=earned,
                                annual_used_from_that_earning_year=used,
                                release_evaluated_on=today,
                                full_calendar_month_worked=full_month,
                                earning_year_attribution_confirmed=attribution_confirmed)
                            row.update(earned=display_days(earned), used=display_days(used),
                                preserved=(None if result.preserved_earned_remainder is None
                                    else display_days(result.preserved_earned_remainder)),
                                released=(None if result.released_part is None
                                    else display_days(result.released_part)),
                                held=(None if result.held_part is None
                                    else display_days(result.held_part)),
                                earliest=result.earliest_release_date.isoformat(),
                                applies=result.exception_applies,
                                unresolved=bool(result.issues) and result.exception_applies)
                        except (ArithmeticError, ValueError, TypeError, KeyError, AttributeError) as exc:
                            # The row says which rule blocked it; a cause with no sentence keeps the screen's own badge.
                            row.update(blocked=True, note=owner_message(exc)[1] or None)
                        rows.append(row)
            truncated_message = None
            if employees_total > len(rows):
                # The sentence is translated here, where the numbers are known, so the page prints one string in its
                # own language instead of three Arabic fragments around two figures (16 Dec 2026).
                from app.i18n import translate_text
                truncated_message = translate_text(
                    'المعاينة بتعرض أول {shown} موظف من أصل {total}. اضبط السنة أو راجع الباقي على حدة.',
                    getattr(request.state, 'language', 'ar') or 'ar',
                ).replace('{shown}', str(len(rows))).replace('{total}', str(employees_total))
            context = dict(admin=admin.username, rows=rows, year=str(earning_year),
                not_ready=not_ready, truncated_message=truncated_message)
            response = templates.TemplateResponse(request=request,
                name='leave_late_year.html', context=context)
            response.headers['Cache-Control'] = 'no-store'
            return response
        except (ValueError, TypeError, SQLAlchemyError) as exc:
            raise HTTPException(400,
                'تعذر عرض حفظ رصيد أواخر السنة. راجع السنة المحددة.') from exc
    return router
