"""Pins of CURRENT overtime-vs-attendance behavior for night shifts, month/year ends, DST and approval state.
Synthetic rows, no database, no product change. Overtime is a duration surplus on the shift's START day only;
it is never an award (see app/overtime_day_source.py)."""
from datetime import date, datetime
from decimal import Decimal, localcontext
from types import SimpleNamespace

import pytest

from app.overtime_day_source import attendance_duration_diagnostic as diag
from app.overtime_policy_preview import preview_overtime_day

D = datetime


def row(work_date, scheduled, actual, minutes, status="approved"):
    return SimpleNamespace(work_date=work_date, status=status, schedule_source="schedule",
                           scheduled_start_at=scheduled[0], scheduled_end_at=scheduled[1],
                           approved_clock_in=actual[0], approved_clock_out=actual[1], worked_minutes=minutes)


NIGHT = (D(2026, 11, 2, 23), D(2026, 11, 3, 7))


def test_night_shift_overtime_crossing_midnight_belongs_to_the_start_day():
    scheduled, extra, issues = diag(row(date(2026, 11, 2), NIGHT, (D(2026, 11, 2, 23), D(2026, 11, 3, 9)), 600), date(2026, 11, 2))
    assert (scheduled, extra, issues) == (480, Decimal(2), ())


@pytest.mark.parametrize("work_date,sched,actual,minutes,extra", [
    (date(2026, 11, 30), (D(2026, 11, 30, 23), D(2026, 12, 1, 7)), (D(2026, 11, 30, 23), D(2026, 12, 1, 9)), 600, 2),   # month end
    (date(2026, 12, 31), (D(2026, 12, 31, 23), D(2027, 1, 1, 7)), (D(2026, 12, 31, 23), D(2027, 1, 1, 8)), 540, 1),      # year end
    (date(2028, 2, 29), (D(2028, 2, 29, 23), D(2028, 3, 1, 7)), (D(2028, 2, 29, 23), D(2028, 3, 1, 7, 30)), 510, Decimal("0.5")),  # leap day
])
def test_overtime_after_midnight_at_month_year_and_leap_day_ends_stays_on_the_start_day(work_date, sched, actual, minutes, extra):
    assert diag(row(work_date, sched, actual, minutes), work_date) == (480, Decimal(extra), ())


def test_exact_or_short_shift_gives_zero_surplus_never_negative():
    assert diag(row(date(2026, 11, 2), NIGHT, (D(2026, 11, 2, 23), D(2026, 11, 3, 7)), 480), date(2026, 11, 2))[1] == 0
    assert diag(row(date(2026, 11, 2), NIGHT, (D(2026, 11, 2, 23), D(2026, 11, 3, 5)), 360), date(2026, 11, 2))[1] == 0


@pytest.mark.parametrize("status", ["needs_review", "ready_for_review", "rejected"])
def test_unapproved_attendance_gives_unknown_not_zero(status):
    scheduled, extra, issues = diag(row(date(2026, 11, 2), NIGHT, (D(2026, 11, 2, 23), D(2026, 11, 3, 9)), 600, status), date(2026, 11, 2))
    assert extra is None and issues == ("attendance_not_approved",)


def test_missing_attendance_row_is_unknown():
    assert diag(None, date(2026, 11, 2)) == (None, None, ("same_day_record_missing",))


def test_clock_out_more_than_one_day_after_the_work_date_is_refused():
    assert diag(row(date(2026, 11, 2), NIGHT, (D(2026, 11, 2, 23), D(2026, 11, 4, 1)), 1560), date(2026, 11, 2))[1:] == (
        None, ("approved_endpoint_order_invalid",))


def test_early_arrival_before_midnight_for_a_00_00_shift_is_refused_not_guessed():
    # CURRENT behavior: clock-in on the previous calendar day is not the work date, so the surplus is unknown.
    sched = (D(2026, 11, 2, 0), D(2026, 11, 2, 8))
    assert diag(row(date(2026, 11, 2), sched, (D(2026, 11, 1, 23, 50), D(2026, 11, 2, 8)), 490), date(2026, 11, 2))[1:] == (
        None, ("approved_endpoint_order_invalid",))


def test_a_different_work_date_is_refused():
    with pytest.raises(ValueError):
        diag(row(date(2026, 11, 2), NIGHT, (D(2026, 11, 2, 23), D(2026, 11, 3, 9)), 600), date(2026, 11, 3))


@pytest.mark.parametrize("work_date,sched,actual,minutes", [
    (date(2026, 10, 29), (D(2026, 10, 29, 23), D(2026, 10, 30, 7)), (D(2026, 10, 29, 23), D(2026, 10, 30, 9)), 600),   # clocks change at the end of October
    (date(2026, 4, 23), (D(2026, 4, 23, 23), D(2026, 4, 24, 7)), (D(2026, 4, 23, 23), D(2026, 4, 24, 9)), 600),         # and at the end of April
])
def test_night_shift_across_a_clock_change_is_unknown_not_guessed(work_date, sched, actual, minutes):
    scheduled, extra, issues = diag(row(work_date, sched, actual, minutes), work_date)
    assert extra is None and issues


def preview(work_date, attendance_date, extra, hours="2", divisor=8, reason=None):
    return preview_overtime_day(work_date=work_date, basic_salary=Decimal(6000),
                                rate_divisor_hours=divisor, manual_hours=Decimal(hours), attendance_date=attendance_date,
                                attendance_extra_hours=None if extra is None else Decimal(extra), override_reason=reason)


def test_night_overtime_comparison_must_use_the_start_day_attendance():
    start_day = date(2026, 11, 30)
    assert preview(start_day, start_day, "2").review_issue is None
    with pytest.raises(ValueError):
        preview(start_day, date(2026, 12, 1), "2")       # the morning after (next month) is not the comparison day


def test_manual_hours_above_the_attendance_surplus_need_authorized_review_at_month_end():
    day = date(2026, 11, 30)
    assert preview(day, day, "1", hours="2").review_issue == "excess_manual_hours_require_reason_and_authorized_review"
    assert preview(day, day, "1", hours="2", reason="synthetic").review_issue == "excess_manual_hours_require_authorized_review"
    assert preview(day, None, None).review_issue == "same_day_attendance_evidence_missing"


def test_9_hour_night_rate_is_basic_only_over_30_over_divisor():
    # Basic only (Mo 29 Nov 2026 12:39:02 AM, 9:06:51 AM "1"): no bonus argument exists. 6000 / 30 / 9 = 22.222...
    # The function divides with 50 digits, so the expected value is computed with 50 too. The divisor is 9 for the
    # maintenance departments (the owner's rule of 5 Dec 2026, through Main); 12 is no longer a divisor.
    with localcontext() as context:
        context.prec = 50
        expected = Decimal(6000) / 30 / 9
        expected_amount = expected * 2
    result = preview(date(2026, 11, 30), date(2026, 11, 30), "2", divisor=9)
    assert result.hourly_rate == expected and result.hourly_rate != Decimal(20)
    # Re-pinned 10 Dec 2026: used to pin the 50-digit product 44.444...; the amount is now the payroll's money for the
    # same hours, 6000*2/30/9 = 44.444... -> 44.44 (ORDER-1/2, Main 10 Dec 2026). The rate above still pins 50 digits.
    assert result.amount_before_rounding == Decimal("44.44") and abs(result.amount_before_rounding - Decimal("44.4444")) < Decimal("0.01")
    with pytest.raises(ValueError):
        preview(date(2026, 11, 30), date(2026, 11, 30), "2", divisor=12)


def test_8_hour_rate_is_exact_basic_only_and_a_bonus_argument_is_refused():
    # 6000 / 30 / 8 = 25 exactly; 2 hours = 50 (was 7200/30/8 = 30 and 60).
    result = preview(date(2026, 11, 30), date(2026, 11, 30), "2", divisor=8)
    assert result.hourly_rate == Decimal(25) and result.amount_before_rounding == Decimal(50)
    with pytest.raises(TypeError):
        preview_overtime_day(work_date=date(2026, 11, 30), basic_salary=Decimal(6000), performance_bonus=Decimal(1200),
                             rate_divisor_hours=8, manual_hours=Decimal(2), attendance_date=date(2026, 11, 30),
                             attendance_extra_hours=Decimal(2))


def test_schedule_ending_two_days_after_the_work_date_is_refused():
    sched = (D(2026, 11, 2, 23), D(2026, 11, 4, 7))
    assert diag(row(date(2026, 11, 2), sched, (D(2026, 11, 2, 23), D(2026, 11, 3, 9)), 600), date(2026, 11, 2)) == (
        None, None, ("schedule_identity_or_order_invalid",))


# ---- survivors of the overtime_day_source mutation sweep ----
WD = date(2026, 11, 2)


def test_schedule_starting_on_another_date_is_refused():
    r = row(WD, (D(2026, 11, 1, 23), D(2026, 11, 2, 7)), (D(2026, 11, 2, 0), D(2026, 11, 2, 8)), 480)
    assert diag(r, WD) == (None, None, ("schedule_identity_or_order_invalid",))


@pytest.mark.parametrize("sched", [(D(2026, 11, 2, 8), D(2026, 11, 2, 8)), (D(2026, 11, 2, 16), D(2026, 11, 2, 8))])
def test_schedule_with_end_equal_or_before_start_is_refused(sched):
    assert diag(row(WD, sched, (D(2026, 11, 2, 8), D(2026, 11, 2, 16)), 480), WD) == (None, None, ("schedule_identity_or_order_invalid",))


@pytest.mark.parametrize("actual", [(D(2026, 11, 2, 8), D(2026, 11, 2, 8)), (D(2026, 11, 2, 16), D(2026, 11, 2, 8))])
def test_clock_out_equal_or_before_clock_in_is_refused(actual):
    assert diag(row(WD, (D(2026, 11, 2, 8), D(2026, 11, 2, 16)), actual, 0), WD)[1:] == (None, ("approved_endpoint_order_invalid",))


def test_missing_worked_minutes_is_reported_even_when_the_endpoints_are_fine():
    assert diag(row(WD, (D(2026, 11, 2, 8), D(2026, 11, 2, 16)), (D(2026, 11, 2, 8), D(2026, 11, 2, 17)), None), WD) == (
        480, None, ("worked_minutes_missing",))


def test_the_scheduled_minutes_are_still_returned_when_the_surplus_is_unknown():
    r = row(WD, (D(2026, 11, 2, 8), D(2026, 11, 2, 16)), (D(2026, 11, 2, 8), D(2026, 11, 2, 17)), 540, status="needs_review")
    assert diag(r, WD) == (480, None, ("attendance_not_approved",))


def test_several_problems_are_all_listed_in_order():
    r = row(WD, (None, None), (None, None), None, status="needs_review")
    assert diag(r, WD) == (None, None, ("attendance_not_approved", "schedule_endpoints_missing", "approved_endpoints_missing"))
