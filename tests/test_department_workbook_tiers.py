from datetime import date
from decimal import Decimal

from app.department_workbook_source import read_workbook_source
from app.department_workbook_tiers import resolve_workbook_tiers
from app.leave_policy_preview import LeavePolicy
from tests.test_department_workbook_source import source_context  # noqa: F401


def test_real_employee_fields_and_unknown_insurance_are_not_tenure(source_context):  # noqa: F811
    db, employee, args = source_context
    employee.birth_date = date(1990, 1, 1)
    employee.prior_insurance_years = Decimal(3)
    db.flush()
    args = {**args, 'month_start': date(2026, 1, 1)}
    facts = read_workbook_source(db, **args)
    policy = LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))
    inputs = {'facts': facts, 'policy': policy, 'age_evaluation_dates': {date(2026, 1, 1): date(2026, 1, 1)}}
    unknown = resolve_workbook_tiers(**inputs, current_insurance_years={(employee.id, date(2026, 1, 1)): None})
    assert not unknown.tiers and unknown.unresolved[0][2] == 'insured_years'
    resolved = resolve_workbook_tiers(**inputs, current_insurance_years={(employee.id, date(2026, 1, 1)): Decimal(7)})
    assert resolved.tiers[employee.id, date(2026, 1, 1)] == 30
    assert not resolved.unresolved


def test_anniversary_month_not_day_and_source_digest_includes_birth(source_context):  # noqa: F811
    db, employee, args = source_context
    args = {**args, 'month_start': date(2026, 2, 1)}
    employee.hire_date = date(2025, 2, 20)
    employee.birth_date = date(1990, 1, 1)
    db.flush()
    before = read_workbook_source(db, **args)
    policy = LeavePolicy(False, False, True, False, 'calendar', 'prorated', False, (90, 180))
    result = resolve_workbook_tiers(facts=before, policy=policy,
        age_evaluation_dates={date(2026, m, 1): date(2026, m, 1) for m in (1, 2)},
        current_insurance_years={(employee.id, date(2026, m, 1)): None for m in (1, 2)})
    assert result.tiers[employee.id, date(2026, 1, 1)] == 15
    assert result.tiers[employee.id, date(2026, 2, 1)] == 21
    employee.birth_date = date(1970, 1, 1); db.flush()
    assert before.digest != read_workbook_source(db, **args).digest


def test_a_disability_flag_in_the_source_grants_45_and_a_version_1_source_reads_as_before(source_context):  # noqa: F811
    """Law 14/2025, article 124 (Main, 9 Dec 2026): the 45-day category travels in source version 2.

    A source built before the bump carries no flag, so it reads exactly as it always did - no tier changes under a
    stored source - and a source rebuilt at version 2 grants 45 to an employee carrying the flag.
    """
    import hashlib
    import json

    from app.department_workbook_source import WorkbookSourceFacts

    db, employee, args = source_context
    args = {**args, 'month_start': date(2026, 1, 1)}
    employee.hire_date = date(2025, 1, 1)
    employee.birth_date = date(1990, 1, 1)
    employee.prior_insurance_years = Decimal(0)
    db.flush()
    policy = LeavePolicy(False, False, True, False, 'calendar', 'prorated', False, (90, 180))
    inputs = {'policy': policy, 'age_evaluation_dates': {date(2026, 1, 1): date(2026, 1, 1)}}
    insurance = {(employee.id, date(2026, 1, 1)): Decimal(0)}
    plain = read_workbook_source(db, **args)
    # hired 1 Jan 2025, so January 2026 is service year 2: 21 days
    assert resolve_workbook_tiers(facts=plain, **inputs,
        current_insurance_years=insurance).tiers[employee.id, date(2026, 1, 1)] == 21
    employee.disability_category = True
    db.flush()
    flagged = read_workbook_source(db, **args)
    assert json.loads(flagged.canonical_json)['version'] == 2
    flagged_evidence = resolve_workbook_tiers(facts=flagged, **inputs, current_insurance_years=insurance)
    assert flagged_evidence.tiers[employee.id, date(2026, 1, 1)] == 45
    # The month is earned from these runs, not from the resolved tier alone: without the flag here the workbook printed
    # 45 and accrued 21 (reviewer, 9 Dec 2026).
    assert flagged_evidence.segments[employee.id, date(2026, 1, 1)] == ((45, 1, 31),)
    # the same source as a version 1 would have stored it: no flag, and the tier it always had
    legacy_source = json.loads(flagged.canonical_json)
    legacy_source['version'] = 1
    for row in legacy_source['employees']:
        row.pop('disability_category', None)
        row.pop('hazardous_work', None)
    text = json.dumps(legacy_source, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    legacy = WorkbookSourceFacts(text, hashlib.sha256(text.encode()).hexdigest(),
                                 plain.employed_dates, plain.missing_service_employee_ids)
    assert resolve_workbook_tiers(facts=legacy, **inputs,
        current_insurance_years=insurance).tiers[employee.id, date(2026, 1, 1)] == 21
