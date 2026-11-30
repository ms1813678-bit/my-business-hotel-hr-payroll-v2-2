"""Insurance entries resolved per month: a correction reaches only months not yet posted (Mo 30 Nov 2026 1:40 AM, option 1).

Pure source-level tests (no database): the earning binding and the tier evidence read the entry in force for each month."""
import json
from datetime import date
from decimal import Decimal

import pytest

from app.department_workbook_source import WorkbookSourceFacts
from app.department_workbook_tiers import resolve_workbook_tiers
from app.insurance_entries import employee_as_of, entry_in_force
from app.leave_month_earning import _earning_binding
from tests.test_tier_day_exact import INS

E1 = dict(id=1, effective_month='2026-01-01', whole_years='10', entered_on='2026-01-01', birth_date=None)   # 10 years: tier 30
E2 = dict(id=2, effective_month='2026-03-01', whole_years='6', entered_on='2026-03-01', birth_date=None)    # corrected to 6: tier 21
EMP = dict(id=7, hire_date='2020-01-01', birth_date=None, prior_insurance_years=None)


def source(month, entries=None, employee=EMP):
    body = dict(month_start=month, employees=[dict(employee)], service_periods=[], register=[], holidays=[])
    if entries is not None:
        body['insurance_entries'] = {'7': entries}
    return body


def evidence(month, entries, employee=EMP):
    facts = WorkbookSourceFacts(canonical_json=json.dumps(source(month, entries, employee)), digest='x', employed_dates=(), missing_service_employee_ids=())
    months = [date(2026, m, 1) for m in range(1, int(month[5:7]) + 1)]
    ages = {m: date(m.year, m.month, 28) for m in months}
    return resolve_workbook_tiers(facts=facts, policy=INS, age_evaluation_dates=ages,
                                  current_insurance_years={(7, m): None for m in months})


def test_entry_in_force_takes_the_latest_effective_entry_not_after_the_month():
    assert entry_in_force([], date(2026, 1, 1)) is None
    assert entry_in_force([E2], date(2026, 2, 1)) is None
    assert entry_in_force([E1, E2], date(2026, 2, 1)) is E1
    assert entry_in_force([E1, E2], date(2026, 3, 1)) is E2
    assert entry_in_force([E2, E1], date(2026, 9, 1)) is E2
    tie = dict(E2, id=3, whole_years='8')
    assert entry_in_force([E2, tie], date(2026, 3, 1)) is tie and entry_in_force([tie, E2], date(2026, 4, 1)) is tie


def test_employee_without_entries_is_returned_unchanged():
    assert employee_as_of(EMP, None, date(2026, 5, 1)) is EMP and employee_as_of(EMP, [], date(2026, 5, 1)) is EMP


def test_a_month_before_any_entry_clears_the_evidence_so_it_can_never_match_a_stored_binding():
    row = employee_as_of(dict(EMP, prior_insurance_years='9', insurance_years_entered_on='2020-01-01'), [E2], date(2026, 1, 1))
    assert row['prior_insurance_years'] is None and row['birth_date'] is None and 'insurance_years_entered_on' not in row


@pytest.mark.parametrize('posted', ['2026-01-01', '2026-02-01'])
def test_a_later_correction_does_not_change_the_binding_of_a_posted_month(posted):
    before = _earning_binding(source('2026-02-01', [E1]), date.fromisoformat(posted))
    after = _earning_binding(source('2026-03-01', [E1, E2]), date.fromisoformat(posted))
    assert before == after
    assert _earning_binding(source('2026-03-01', [E1, E2]), date(2026, 3, 1)) != _earning_binding(source('2026-03-01', [E1]), date(2026, 3, 1))


def test_binding_without_entries_is_byte_identical_to_the_row_values():
    plain = dict(EMP, prior_insurance_years='9', insurance_years_entered_on='2024-05-01')
    assert _earning_binding(source('2026-03-01', None, plain), date(2026, 3, 1)) == _earning_binding(source('2026-03-01', [], plain), date(2026, 3, 1))


def test_tier_evidence_follows_the_entry_in_force_for_each_month():
    tiers = evidence('2026-04-01', [E1, E2])
    assert [tiers.tiers[7, date(2026, m, 1)] for m in (1, 2, 3, 4)] == [30, 30, 21, 21]
    assert tiers.segments[7, date(2026, 2, 1)] == ((30, 1, 28),) and tiers.segments[7, date(2026, 3, 1)] == ((21, 1, 31),)


def test_a_correction_cannot_reach_back_into_a_posted_month_through_the_tier_evidence():
    kept = evidence('2026-02-01', [E1])
    corrected = evidence('2026-04-01', [E1, E2])
    assert kept.tiers[7, date(2026, 1, 1)] == corrected.tiers[7, date(2026, 1, 1)] == 30
    assert kept.tiers[7, date(2026, 2, 1)] == corrected.tiers[7, date(2026, 2, 1)] == 30


# ---- preview consistency (same day-exact code as the earning) and device refusal ----
from types import SimpleNamespace

from app.leave_day_calculations import annual_month_accrued  # noqa: F401
from app.leave_exact_month import calculate_exact_month_segments
from app.leave_month_preview import preview_month_balances
from app.leave_preview_segments import DEVICE_HISTORY_UNAVAILABLE, effective_device_role, preview_month_segments
from app.leave_read_model import RegisterEvidenceSummary

BASELINE = dict(id=1, effective_month=None, whole_years='9', entered_on=None, birth_date=None)


def _preview(month, employee, entries, unpaid=(), sick=(), role='main'):
    first = preview_month_segments(employee=employee, entries=entries, month=month, policy=INS, device_role=role)
    return first


def test_segments_for_the_preview_match_resolve_workbook_tiers_for_an_employee_with_entries():
    entries = [E1, E2]
    for month in (date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)):
        got = preview_month_segments(employee=EMP, entries=entries, month=month, policy=INS)
        assert got.reason is None
        tiers = evidence(f'2026-{month.month:02d}-01', entries)
        assert got.segments == tiers.segments[7, month]


def test_preview_annual_equals_the_earning_kernel_for_a_split_month_with_unpaid_and_sick_days():
    month = date(2026, 6, 1)
    employee = dict(EMP, hire_date='2025-06-15', prior_insurance_years='2')            # first anniversary on 15 June: tier 15 -> 21 inside the month
    got = preview_month_segments(employee=employee, entries=None, month=month, policy=INS, current_insurance=Decimal(0))
    assert got.reason is None and len(got.segments) == 2
    employed = frozenset(date(2026, 6, d) for d in range(1, 31))
    unpaid = {date(2026, 6, 3), date(2026, 6, 20)}
    sick = {date(2026, 6, 16)}
    ev = RegisterEvidenceSummary(employed_days=30, present_days=30 - 3 - 1,
        codes={'W': 0, 'H': 0, 'A': 1, 'S': 1, 'U': 2}, unknown_days=0, conflicting_dates=(), service_evidence_missing=False, notes=())
    result = preview_month_balances(evidence=ev, annual_tier=15, month_start=month, employed=employed, holidays=set(),
        sick_dates=sick, opening_weekly=Decimal(0), opening_holiday=Decimal(0), opening_annual=Decimal(0), policy=INS,
        annual_segments=got.segments, unpaid_dates=unpaid)
    parts = []
    for tier, first_day, last_day in got.segments:
        run = [d for d in employed if first_day <= d.day <= last_day]
        parts.append((tier, len(run), sum(d in unpaid for d in run), sum(d in sick for d in run)))
    kernel = calculate_exact_month_segments(segments=parts, days_in_month=30, holiday_days=0, weekly_employed=30,
        weekly_unpaid=2, weekly_sick=1, annual_deduct_unpaid=INS.annual_deduct_unpaid_absence,
        annual_deduct_sick=INS.annual_deduct_sick)
    from fractions import Fraction
    assert abs(Fraction(result.annual_accrued) - kernel.annual) < Fraction(1, 10**20)   # Decimal preview vs exact Fraction kernel
    whole = preview_month_balances(evidence=ev, annual_tier=15, month_start=month, employed=employed, holidays=set(),
        sick_dates=sick, opening_weekly=Decimal(0), opening_holiday=Decimal(0), opening_annual=Decimal(0), policy=INS)
    assert abs(Fraction(whole.annual_accrued) - kernel.annual) > Fraction(1, 100)       # the old whole-month preview was wrong on a split month


def test_a_secondary_device_never_gets_a_number_even_for_the_open_month_with_a_visible_mirror():
    mirror = dict(EMP, prior_insurance_years='10', insurance_years_entered_on='2026-01-01')
    got = preview_month_segments(employee=mirror, entries=None, month=date(2026, 4, 1), policy=INS, device_role='secondary')
    assert got.segments is None and got.reason == DEVICE_HISTORY_UNAVAILABLE
    assert effective_device_role(SimpleNamespace(sync_enabled=True, sync_device_role='secondary')) == 'secondary'
    assert effective_device_role(SimpleNamespace(sync_enabled=False, sync_device_role='secondary')) == 'main'
    assert effective_device_role(SimpleNamespace(sync_enabled=True, sync_device_role='main')) == 'main'


def test_unresolved_evidence_is_incomplete_not_a_tier():
    got = preview_month_segments(employee=EMP, entries=None, month=date(2026, 4, 1), policy=INS)
    assert got.segments is None and got.reason.startswith('unresolved_evidence')


def test_baseline_without_a_date_is_in_force_for_every_month_and_below_any_entry():
    assert entry_in_force([BASELINE], date(1999, 1, 1)) is BASELINE
    assert entry_in_force([E2, BASELINE], date(2026, 2, 1)) is BASELINE
    assert entry_in_force([BASELINE, E2], date(2026, 3, 1)) is E2
    row = employee_as_of(EMP, [BASELINE], date(2026, 2, 1))
    assert row['prior_insurance_years'] == '9' and 'insurance_years_entered_on' not in row


# ---- Mo 30 Nov 2026 11:09, Q1 option 1: a typed entry applies from day 1 of its open month ----
def test_mid_month_entry_counts_its_typed_years_from_day_one_of_the_month():
    corrected = dict(id=9, kind='entry', effective_month='2026-11-01', whole_years='10', entered_on='2026-11-20', birth_date=None)
    got = evidence('2026-11-01', [corrected]).segments[7, date(2026, 11, 1)]
    assert got == ((30, 1, 30),)                                    # 10 years from 1 November, not from the 20th
    preview = preview_month_segments(employee=EMP, entries=[corrected], month=date(2026, 11, 1), policy=INS)
    assert preview.segments == ((30, 1, 30),)


def test_the_same_values_on_a_row_without_entries_keep_the_old_contract():
    legacy = dict(EMP, prior_insurance_years='10', insurance_years_entered_on='2026-11-20')
    got = evidence('2026-11-01', None, legacy).segments[7, date(2026, 11, 1)]
    assert got != ((30, 1, 30),) and got[-1][0] == 30 and got[0][0] != 30   # 30 only from the 20th


def test_a_baseline_keeps_the_legacy_contract_and_the_hold_flag_never_reaches_the_binding():
    base = dict(id=1, kind='baseline', effective_month=None, whole_years='10', entered_on='2026-11-20', birth_date=None)
    got = evidence('2026-11-01', [base]).segments[7, date(2026, 11, 1)]
    assert got[0][0] != 30 and got[-1][0] == 30
    corrected = dict(id=9, kind='entry', effective_month='2026-11-01', whole_years='10', entered_on='2026-11-20', birth_date=None)
    assert employee_as_of(EMP, [corrected], date(2026, 11, 1))['_hold_before_entry'] is True
    assert employee_as_of(EMP, [base], date(2026, 11, 1))['_hold_before_entry'] is False
    assert _earning_binding(source('2026-11-01', [corrected]), date(2026, 11, 1)) is not None
    assert '_hold_before_entry' not in json.dumps(source('2026-11-01', [corrected]))
