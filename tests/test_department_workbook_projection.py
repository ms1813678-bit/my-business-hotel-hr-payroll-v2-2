import json
from datetime import date
from decimal import Decimal

import pytest

from app.department_workbook_projection import project_earned_workbook
from app.department_workbook_source import read_workbook_source
from app.leave_policy_preview import LeavePolicy
from app.models import EmployeeServicePeriod, LeaveRegisterEntry
from tests.test_department_workbook_source import source_context  # noqa: F401


@pytest.fixture
def projection_context(source_context):  # noqa: F811
    db, employee, args = source_context
    # Target January: actual source facts, deliberately synthetic supplied policy.
    args = {**args, 'month_start': date(2026, 1, 1)}
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2026, 1, 1)))
    for n in range(1, 32):
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 1, n),
            code='W' if n == 2 else '', source='synthetic', recorded_by='synthetic', revision=1))
    db.flush()
    facts = read_workbook_source(db, **args)
    policy = LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))
    opening = {(employee.id, c): Decimal(-1) for c in ('A', 'H', 'W')}
    tiers = {(employee.id, date(2026, 1, 1)): 15}
    return facts, policy, opening, tiers


def test_real_source_projection_is_earned_only_exact_and_not_current_ledger_sum(projection_context):
    facts, policy, opening, tiers = projection_context
    result = project_earned_workbook(facts=facts, policy=policy, opening=opening, annual_tiers=tiers)
    employee = result.employees[0]
    assert result.earned_only and not result.establishes_spendable_credit
    assert employee.annual.entitled_through_month_end == Decimal('1.25')
    assert employee.weekly.entitled_through_month_end == Decimal('4.4285714285714285714285714285714285714285714285714')
    assert employee.weekly.used_before_month == 0  # Target-month usage stays live in workbook.
    assert employee.weekly.carry == -1
    assert len(employee.employed_dates) == 31
    modified = {key: value + 1 for key, value in opening.items()}
    assert result.source_digest != project_earned_workbook(facts=facts, policy=policy, opening=modified, annual_tiers=tiers).source_digest


@pytest.mark.parametrize('missing', ['opening', 'tier'])
def test_missing_projection_inputs_never_inferred_zero(projection_context, missing):
    facts, policy, opening, tiers = projection_context
    if missing == 'opening': opening = {}
    else: tiers = {}
    with pytest.raises(ValueError):
        project_earned_workbook(facts=facts, policy=policy, opening=opening, annual_tiers=tiers)


def test_cumulative_projection_separates_prior_usage_from_target_month(source_context):  # noqa: F811
    db, employee, args = source_context
    args = {**args, 'month_start': date(2026, 2, 1)}
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2026, 1, 31)))
    from datetime import timedelta
    for offset in range(29):
        day = date(2026, 1, 31) + timedelta(days=offset)
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=day,
            code='A' if offset == 0 else '', source='synthetic', recorded_by='synthetic', revision=1))
    db.flush()
    facts = read_workbook_source(db, **args)
    policy = LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))
    result = project_earned_workbook(facts=facts, policy=policy,
        opening={(employee.id, c): Decimal(0) for c in ('A', 'H', 'W')},
        annual_tiers={(employee.id, date(2026, m, 1)): 15 for m in (1, 2)})
    assert result.employees[0].annual.used_before_month == 1
    assert len(result.employees[0].employed_dates) == 28
    assert result.employees[0].annual.entitled_through_month_end > Decimal('1.25')


def test_missing_day_stays_unresolved_not_present(projection_context):
    import json
    from dataclasses import replace
    facts, policy, opening, tiers = projection_context
    source = json.loads(facts.canonical_json)
    source['register'][0]['code'] = None
    changed = replace(facts, canonical_json=json.dumps(source))
    with pytest.raises(ValueError, match='Unknown'):
        project_earned_workbook(facts=changed, policy=policy, opening=opening, annual_tiers=tiers)


def test_explicit_target_planning_preserves_unknown_not_presence(projection_context):
    import json
    from dataclasses import replace
    facts, policy, opening, tiers = projection_context
    source = json.loads(facts.canonical_json)
    source['register'] = []
    changed = replace(facts, canonical_json=json.dumps(source))
    result = project_earned_workbook(facts=changed, policy=policy, opening=opening,
                                    annual_tiers=tiers, planning_target_month=True)
    assert result.unresolved_target_days == ((result.employees[0].employee_id, 31),)
    assert result.employees[0].annual.entitled_through_month_end == Decimal('1.25')
    assert not result.establishes_spendable_credit
    assert json.loads(changed.canonical_json)['register'] == []
    source['register'] = [{'employee_id': result.employees[0].employee_id, 'work_date': '2026-01-02', 'code': 'U'}]
    reduced = project_earned_workbook(facts=replace(changed, canonical_json=json.dumps(source)),
        policy=policy, opening=opening, annual_tiers=tiers, planning_target_month=True)
    # Mo 4 Dec 2026 21:05: an unpaid day does not reduce the annual entitlement.
    assert reduced.employees[0].annual.entitled_through_month_end == Decimal('1.25')
    assert reduced.unresolved_target_days[0][1] == 30


def test_midmonth_opening_clips_accrual_not_calendar_denominator(projection_context):
    facts, policy, opening, tiers = projection_context
    result = project_earned_workbook(facts=facts, policy=policy, opening=opening,
        annual_tiers=tiers, opening_effective_start=date(2026, 1, 17))
    row = result.employees[0]
    assert row.annual.entitled_through_month_end == Decimal('0.60483870967741935483870967741935483870967741935484')
    assert len(row.employed_dates) == 31  # Opening basis is NOT employment start.
    assert row.window_start == date(2026, 1, 1)
    assert result.opening_effective_start == date(2026, 1, 17)
    assert row.annual.carry == Decimal(-1)


def test_projection_digest_binds_the_day_segments_only_when_a_month_really_splits(projection_context):
    facts, policy, opening, tiers = projection_context
    key = next(iter(tiers))
    def digest(segments):
        return project_earned_workbook(facts=facts, policy=policy, opening=opening, annual_tiers=tiers,
            tier_segments=segments).source_digest
    plain = digest(None)
    whole = digest({key: ((15, 1, 31),)})
    split_a = digest({key: ((15, 1, 14), (21, 15, 31))})
    split_b = digest({key: ((15, 1, 15), (21, 16, 31))})
    assert plain == whole
    assert len({plain, split_a, split_b}) == 3


def test_an_opening_basis_before_the_window_is_shown_from_the_window_start(projection_context):
    """Main, 9 Dec 2026 (the reviewer's case): basis 25 Nov 2025 with a 2026 target was refused by a second guard under the
    first one. A basis before the window is the same rule as a hire inside it: shown from the window start, and usage
    after the basis is still counted once, so clipping adds no accrual."""
    import pytest
    facts, policy, opening, tiers = projection_context
    plain = project_earned_workbook(facts=facts, policy=policy, opening=opening, annual_tiers=tiers)
    clipped = project_earned_workbook(facts=facts, policy=policy, opening=opening, annual_tiers=tiers,
                                      opening_effective_start=date(2025, 11, 25))
    assert clipped.opening_effective_start == date(2026, 1, 1)
    assert clipped.employees[0].annual.entitled_through_month_end == plain.employees[0].annual.entitled_through_month_end
    assert clipped.employees[0].annual.carry == plain.employees[0].annual.carry
    # A basis AFTER the selected month is the one case with no meaning, and it stays refused.
    with pytest.raises(ValueError):
        project_earned_workbook(facts=facts, policy=policy, opening=opening, annual_tiers=tiers,
                                opening_effective_start=date(2026, 3, 1))


def test_usage_before_the_window_start_still_counts_and_before_the_basis_does_not(source_context):  # noqa: F811
    """Main, 9 Dec 2026: an opening basis recorded in November lost every usage of the rest of that year, so the employee
    gained those days back. Accrual is clipped at the window start; usage never is. Both directions here: with a basis
    before the two usage days they are deducted, and with a basis after them they are not."""
    from datetime import timedelta
    from app.models import EmployeeServicePeriod, LeaveRegisterEntry
    db, employee, args = source_context
    args = {**args, 'month_start': date(2026, 6, 1), 'window_start': date(2026, 1, 1)}
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2025, 1, 1)))
    usage_days = {date(2025, 12, 26), date(2025, 12, 29)}
    day = date(2025, 11, 25)
    while day <= date(2026, 6, 30):
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=day,
            code='A' if day in usage_days else 'W', source='synthetic', recorded_by='synthetic', revision=1))
        day += timedelta(days=1)
    db.flush()
    facts = read_workbook_source(db, **{**args, 'prior_usage_from': date(2025, 11, 25)})
    carried = json.loads(facts.canonical_json)['pre_window_usage']
    assert [r['work_date'] for r in carried if r['code'] == 'A'] == ['2025-12-26', '2025-12-29']
    assert max(r['work_date'] for r in carried) < '2026-01-01'   # the window itself is read by the register query
    policy = LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))
    opening = {(employee.id, 'A'): Decimal(10), (employee.id, 'H'): Decimal(0), (employee.id, 'W'): Decimal(0)}
    tiers = {(employee.id, date(2026, m, 1)): 15 for m in range(1, 7)}

    before = project_earned_workbook(facts=facts, policy=policy, opening=opening, annual_tiers=tiers,
                                     opening_effective_start=date(2025, 11, 25))
    assert before.employees[0].annual.used_before_month == Decimal(2)   # both December days deducted

    after = project_earned_workbook(facts=facts, policy=policy, opening=opening, annual_tiers=tiers,
                                    opening_effective_start=date(2026, 1, 1))
    assert after.employees[0].annual.used_before_month == Decimal(0)    # both precede the basis, so neither counts


def test_the_export_refusal_prints_the_opening_date_in_arabic():
    """Main, 9 Dec 2026: the refusal names the opening date, and an Arabic page prints it the Arabic way."""
    from app.i18n import format_arabic_date
    assert format_arabic_date(date(2025, 11, 25)) == '25 نوفمبر 2025'
    assert format_arabic_date(date(2026, 1, 1)) == '1 يناير 2026'
    assert format_arabic_date(None) == ''
