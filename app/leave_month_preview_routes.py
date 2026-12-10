# ruff: noqa: B008
"""Read-only earned-balance month projection for every employee. No posting authority."""
from calendar import monthrange
from datetime import date
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from app.db import SessionLocal
from app.open_month import today_cairo
from app.dependencies import require_staff_write
from app.leave_day_calculations import employed_dates
from app.leave_exact_amount import display_days
from app.leave_exact_read import exact_ledger_balance
from app.leave_termination_evidence import is_under_six_months
from app.leave_month_preview import preview_month_balances, shown_balance
from app.leave_year_policy import YearPolicies
from app.leave_read_model import register_evidence_summary
from app.config import settings
from app.leave_tier_preview import annual_tier_preview
from app.insurance_entry_service import load_entries
from app.leave_preview_segments import DEVICE_HISTORY_UNAVAILABLE, effective_device_role, preview_month_segments
from app.refusal_messages import DEVICE_SENTENCES
from app.models import (AbsenceDayWeight, AdminAccount, Employee, EmployeeServicePeriod, LeaveHoliday,
                        LeaveMonthEarning, LeaveRegisterEntry, LeaveType)
from app.localized_names import employee_name


def month_preview_router(templates):
    router = APIRouter()

    @router.get('/leave/month-preview')
    def page(request: Request, month: str | None = None,
             admin: AdminAccount = Depends(require_staff_write)):
        try:
            today = today_cairo()
            first = date(today.year, today.month, 1)
            default = date(first.year if first.month > 1 else first.year - 1,
                           first.month - 1 if first.month > 1 else 12, 1)
            if month:
                import re
                if re.fullmatch('[0-9]{4}-[0-9]{2}', month) is None:
                    raise ValueError('Explicit year-month required.')
                month_start = date.fromisoformat(month + '-01')
            else:
                month_start = default
            if month_start.year < 2000 or month_start.year > 2100:
                raise ValueError('First day of the selected month required.')
            end = date(month_start.year, month_start.month,
                monthrange(month_start.year, month_start.month)[1])
            with SessionLocal() as db, db.no_autoflush:
                policy = YearPolicies(db, request, admin).for_year(month_start.year)
                holidays = set(db.scalars(select(LeaveHoliday.holiday_date).where(
                    LeaveHoliday.holiday_date >= month_start, LeaveHoliday.holiday_date <= end)).all())
                kinds = {k.code: k for k in db.scalars(select(LeaveType).where(
                    LeaveType.tracks_balance.is_(True))).all()}
                codes = ('weekly_rest', 'official_holiday', 'annual')
                # A posted month is already in the ledger; its accrual must not be added to it a second time.
                posted_months = set(db.scalars(select(LeaveMonthEarning.employee_id).where(
                    LeaveMonthEarning.month_start == month_start)).all())
                rows = []
                employees = db.scalars(select(Employee).order_by(Employee.code).limit(500)).all()
                for employee in employees:
                    row = dict(code=employee.code, name=employee_name(employee, getattr(request.state, 'language', 'ar') or 'ar'), blocked=False, note='')
                    try:
                        evidence = register_evidence_summary(db, employee.id, month_start, end)
                        periods = db.scalars(select(EmployeeServicePeriod).where(
                            EmployeeServicePeriod.employee_id == employee.id)).all()
                        employed = frozenset(employed_dates(month_start, end,
                            [(p.start_date, p.end_date) for p in periods]))
                        sick = set(db.scalars(select(LeaveRegisterEntry.work_date).where(
                            LeaveRegisterEntry.employee_id == employee.id,
                            LeaveRegisterEntry.work_date >= month_start,
                            LeaveRegisterEntry.work_date <= end,
                            LeaveRegisterEntry.code == 'S')).all())
                        unpaid = set(db.scalars(select(LeaveRegisterEntry.work_date).where(
                            LeaveRegisterEntry.employee_id == employee.id,
                            LeaveRegisterEntry.work_date >= month_start,
                            LeaveRegisterEntry.work_date <= end,
                            LeaveRegisterEntry.code == 'U')).all())
                        # The same day-exact tier code the month earning uses. A secondary device holds no insurance
                        # history and cannot know the open month or whether its mirror is current: no figure there.
                        shown = preview_month_segments(employee=dict(hire_date=employee.hire_date,
                            birth_date=employee.birth_date, prior_insurance_years=employee.prior_insurance_years,
                            insurance_years_entered_on=employee.insurance_years_entered_on,
                            # Law 14/2025, article 124: without the flag here the segments read as no flag and the
                            # screen printed 1.75 days where the workbook and the posting printed 3.75 (reviewer,
                            # 9 Dec 2026). hazardous_work travels with it for the notice, never as a tier.
                            disability_category=bool(employee.disability_category),
                            hazardous_work=bool(employee.hazardous_work)),
                            entries=load_entries(db, employee.id), month=month_start, policy=policy,
                            device_role=effective_device_role(settings))
                        if shown.reason == DEVICE_HISTORY_UNAVAILABLE:
                            row.update(blocked=True, note=DEVICE_SENTENCES['device_history'])
                            rows.append(row)
                            continue
                        # The tier always comes from the one function that knows every category, never from the first
                        # run of the segments: reading it back out of the segments is what let a screen print one tier
                        # while the posting earned another (reviewer, 9 Dec 2026).
                        hire = employee.hire_date
                        service_year = max(1, month_start.year - hire.year
                            - ((month_start.month, 1) < (hire.month, hire.day)) + 1)
                        age = None
                        if employee.birth_date is not None:
                            b = employee.birth_date
                            age = month_start.year - b.year - ((month_start.month, 1) < (b.month, b.day))
                        tier = annual_tier_preview(service_year=service_year, age_years=age,
                            insured_years=employee.prior_insurance_years, policy=policy,
                            previous_service_years=employee.previous_service_years or 0,
                            # Law 14/2025, article 124: 45 days for a person with a disability, as its own category.
                            disability=bool(employee.disability_category))
                        # shown.segments is None means unresolved age/insurance evidence: the provisional tier keeps its
                        # visible warning badge, exactly as before, and is never presented as a resolved tier.
                        from fractions import Fraction
                        openings = {c: Fraction(exact_ledger_balance(db, employee.id, kinds[c].id))
                            for c in codes if c in kinds}
                        # Zero-opening preview keeps the pure Decimal module exact;
                        # the exact rational opening is added back linearly below.
                        result = preview_month_balances(evidence=evidence, annual_tier=tier.tier,
                            month_start=month_start, employed=employed, holidays=holidays,
                            sick_dates=sick, opening_weekly=Decimal(0),
                            opening_holiday=Decimal(0),
                            opening_annual=Decimal(0), policy=policy,
                            annual_segments=shown.segments, unpaid_dates=unpaid,
                            heavy_dates=frozenset(db.scalars(select(AbsenceDayWeight.work_date).where(
                                AbsenceDayWeight.employee_id == employee.id, AbsenceDayWeight.work_date >= month_start,
                                AbsenceDayWeight.work_date <= end)).all()))
                        row.update(worked=evidence.employed_days,
                            weekly_accrued=display_days(result.weekly_accrued),
                            holiday_accrued=display_days(result.holiday_credited),
                            annual_accrued=display_days(result.annual_accrued),
                            weekly_balance=display_days(shown_balance(
                                ledger_balance=openings.get('weekly_rest', Fraction(0)),
                                month_contribution=result.weekly_balance,
                                posted=employee.id in posted_months)),
                            holiday_balance=display_days(shown_balance(
                                ledger_balance=openings.get('official_holiday', Fraction(0)),
                                month_contribution=result.holiday_balance,
                                posted=employee.id in posted_months)),
                            annual_balance=display_days(shown_balance(
                                ledger_balance=openings.get('annual', Fraction(0)),
                                month_contribution=result.annual_balance,
                                posted=employee.id in posted_months)),
                            tier_unresolved=bool(tier.unresolved_evidence))
                    except (ArithmeticError, ValueError, TypeError, KeyError, AttributeError):
                        row.update(blocked=True,
                            note='أيام غير محسومة أو أدلة ناقصة — تُحسم المراجعة أولًا')
                    # Mo, 5 Dec 2026 00:50 (through Main, item 53): every employee under six months of service carries
                    # the mark in the whole balance sheet. Service length is measured to the last day of the month being
                    # shown, by the same helper the termination screen uses.
                    row['under_six'] = is_under_six_months(employee.hire_date, end)
                    rows.append(row)
                context = dict(admin=admin.username, rows=rows, month=month_start.isoformat(),
                    month_label=month_start.strftime('%Y-%m'),
                    # Article 124 of law 14/2025: less than six months of service is no annual-leave entitlement at
                    # all, and the screen says so instead of printing a number (Main, 9 Dec 2026). HR grants the
                    # exception through the manual tools that already exist; the system never grants it by itself.
                    annual_refusal='لم تكتمل مدة الخدمة المطلوبة قانونًا لاستحقاق الإجازة السنوية')
                response = templates.TemplateResponse(request=request,
                    name='leave_month_preview.html', context=context)
                response.headers['Cache-Control'] = 'no-store'
                return response
        except (ValueError, TypeError, SQLAlchemyError) as exc:
            raise HTTPException(400, 'تعذر عرض الإسقاط الشهري. راجع الشهر المحدد.') from exc
    return router
