"""Stored tier policy versions with an effective year (migration 0092). Owner rule: Mo 28 Nov 18:32:42,
"2- تسري من العام 2027 و 2026 كما هي". Mo 30 Nov 12:08:51 AM "2026 كمان" moved the earliest year to 2026. Writer defaults: year 2026 when the tier switches change, later-saved wins."""
from dataclasses import asdict, replace

import pytest
from sqlalchemy import func, select

from app.leave_policy_edit import confirm_policy_edit, prepare_policy_edit, read_policy_edit
from app.leave_policy_effective import policy_for_year
from app.leave_policy_store import OWNER_DEFAULT_POLICY, load_policy_schedule, persist_policy_version
from app.models import AuditLog, LeaveBalanceTransaction, LeaveMonthClose, LeaveOpeningSelection, LeavePolicyVersion
from tests.test_department_workbook_store import context  # noqa


def fields(**over):
    base = {k: ('true' if v else 'false') if type(v) is bool else ','.join(map(str, v)) if type(v) is tuple else v
            for k, v in asdict(OWNER_DEFAULT_POLICY).items()}
    return {**base, **over}


def counts(db):
    return [db.scalar(select(func.count()).select_from(m)) for m in (LeaveBalanceTransaction, LeaveOpeningSelection, LeaveMonthClose)]


def test_tier_change_defaults_to_2026_applies_from_2026_and_touches_no_balance(context):
    db, _a, _s, auth, _r, _p = context
    base = persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic base', **auth)
    assert base.effective_from_year is None
    before = counts(db)
    draft = prepare_policy_edit(db, base_policy_id=base.id, fields=fields(tier30_by_age_50='false'), reason='Synthetic tier', **auth)
    assert draft.effective_from_year == 2026
    saved_id = confirm_policy_edit(db, draft_id=draft.id, reviewed_sha256=draft.review_sha256, human_confirmed=True, **auth)
    saved = db.get(LeavePolicyVersion, saved_id)
    assert saved.effective_from_year == 2026
    schedule = load_policy_schedule(db, **auth)
    assert [s.effective_from_year for s in schedule] == [2026]
    new = replace(OWNER_DEFAULT_POLICY, tier30_by_age_50=False)
    assert policy_for_year(2025, schedule, OWNER_DEFAULT_POLICY) == OWNER_DEFAULT_POLICY       # before the year as is
    assert policy_for_year(2026, schedule, OWNER_DEFAULT_POLICY) == new and policy_for_year(2027, schedule, OWNER_DEFAULT_POLICY) == new
    assert counts(db) == before                                                              # nothing recalculated
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.reason.like('%effective_from_year=2026%'))) == 1


def test_year_2025_or_earlier_is_refused_and_writes_nothing(context):
    db, _a, _s, auth, _r, _p = context
    base = persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic base', **auth)
    from app.models import LeavePolicyEditDraft
    drafts = db.scalar(select(func.count()).select_from(LeavePolicyEditDraft))
    for year in (2025, 2024, 0, True, '2027'):
        with pytest.raises(ValueError):
            prepare_policy_edit(db, base_policy_id=base.id, fields=fields(tier30_by_age_50='false'), reason='Synthetic', effective_from_year=year, **auth)
    with pytest.raises(ValueError):
        persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic', effective_from_year=2025, **auth)
    assert db.scalar(select(func.count()).select_from(LeavePolicyEditDraft)) == drafts
    assert db.scalar(select(func.count()).select_from(LeavePolicyVersion)) == 1


def test_non_tier_edit_carries_no_year_and_a_year_on_it_is_refused(context):
    db, _a, _s, auth, _r, _p = context
    base = persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic base', **auth)
    draft = prepare_policy_edit(db, base_policy_id=base.id, fields=fields(annual_deduct_sick='true'), reason='Synthetic', **auth)
    assert draft.effective_from_year is None
    saved = db.get(LeavePolicyVersion, confirm_policy_edit(db, draft_id=draft.id, reviewed_sha256=draft.review_sha256, human_confirmed=True, **auth))
    assert saved.effective_from_year is None and load_policy_schedule(db, **auth) == ()
    with pytest.raises(ValueError):
        prepare_policy_edit(db, base_policy_id=base.id, fields=fields(annual_deduct_sick='true'), reason='Synthetic', effective_from_year=2027, **auth)


def test_same_policy_with_another_year_is_a_distinct_version_and_the_later_save_wins_per_year(context):
    db, _a, _s, auth, _r, _p = context
    new = replace(OWNER_DEFAULT_POLICY, tier30_by_age_50=False)
    other = replace(OWNER_DEFAULT_POLICY, tier30_by_age_50=False, tier30_by_insurance_years=False)
    v27 = persist_policy_version(db, policy=new, reason='Synthetic 27', effective_from_year=2027, **auth)
    v29 = persist_policy_version(db, policy=new, reason='Synthetic 29', effective_from_year=2029, **auth)
    assert v27.id != v29.id and persist_policy_version(db, policy=new, reason='Synthetic again', effective_from_year=2027, **auth).id == v27.id
    later = persist_policy_version(db, policy=other, reason='Synthetic 27 replaced', effective_from_year=2027, **auth)
    schedule = load_policy_schedule(db, **auth)
    assert [s.effective_from_year for s in schedule] == [2027, 2029]
    assert policy_for_year(2028, schedule, OWNER_DEFAULT_POLICY) == other and later.effective_from_year == 2027
    assert policy_for_year(2026, schedule, OWNER_DEFAULT_POLICY) == OWNER_DEFAULT_POLICY


def test_digest_binds_the_year_and_a_tampered_year_is_refused(context):
    db, _a, _s, auth, _r, _p = context
    base = persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic base', **auth)
    draft = prepare_policy_edit(db, base_policy_id=base.id, fields=fields(tier30_by_age_50='false'), reason='Synthetic', effective_from_year=2028, **auth)
    draft.effective_from_year = 2027; db.flush()                      # changed after the review
    with pytest.raises(ValueError):
        read_policy_edit(db, draft_id=draft.id, **auth)
    with pytest.raises(ValueError):
        confirm_policy_edit(db, draft_id=draft.id, reviewed_sha256=draft.review_sha256, human_confirmed=True, **auth)
    assert db.scalar(select(func.count()).select_from(LeavePolicyVersion).where(LeavePolicyVersion.effective_from_year.is_not(None))) == 0


def test_replayed_confirm_returns_the_same_version(context):
    db, _a, _s, auth, _r, _p = context
    base = persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic base', **auth)
    draft = prepare_policy_edit(db, base_policy_id=base.id, fields=fields(tier30_by_insurance_years='false'), reason='Synthetic', effective_from_year=2028, **auth)
    first = confirm_policy_edit(db, draft_id=draft.id, reviewed_sha256=draft.review_sha256, human_confirmed=True, **auth)
    again = confirm_policy_edit(db, draft_id=draft.id, reviewed_sha256=draft.review_sha256, human_confirmed=True, **auth)
    assert first == again and db.get(LeavePolicyVersion, first).effective_from_year == 2028
    assert db.scalar(select(func.count()).select_from(LeavePolicyVersion)) == 2


def test_stored_check_constraint_refuses_2025_even_if_code_is_bypassed(context):
    db, _a, _s, auth, _r, _p = context
    row = persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic base', **auth)
    row.effective_from_year = 2025
    from sqlalchemy.exc import IntegrityError

    # The stored check constraint is what refuses this, and it says so by name; a bare `pytest.raises(Exception)`
    # would also have accepted a typo in the test (review, 10 Dec 2026).
    with pytest.raises(IntegrityError, match='ck_leave_policy_versions_effective_year'):
        db.flush()
    db.rollback()


def test_matching_lookup_distinguishes_same_content_saved_for_different_years(context):
    from hashlib import sha256
    from types import SimpleNamespace
    from app.leave_policy_store import canonical_policy, matching_policy_id
    db, _a, _s, auth, _r, _p = context
    base = persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic base', **auth)
    new = replace(OWNER_DEFAULT_POLICY, tier30_by_age_50=False)
    v27 = persist_policy_version(db, policy=new, reason='Synthetic 2027', effective_from_year=2027, **auth)
    v29 = persist_policy_version(db, policy=new, reason='Synthetic 2029', effective_from_year=2029, **auth)
    plain = persist_policy_version(db, policy=new, reason='Synthetic unscheduled', **auth)
    assert len({v27.id, v29.id, plain.id}) == 3 and v27.policy_sha256 == v29.policy_sha256 == plain.policy_sha256
    digest = sha256(canonical_policy(new).encode()).hexdigest()
    epoch = auth['expected_epoch']
    assert matching_policy_id(db, digest=digest, effective_from_year=2027, expected_epoch=epoch) == v27.id
    assert matching_policy_id(db, digest=digest, effective_from_year=2029, expected_epoch=epoch) == v29.id
    assert matching_policy_id(db, digest=digest, effective_from_year=None, expected_epoch=epoch) == plain.id
    assert matching_policy_id(db, digest=digest, effective_from_year=2031, expected_epoch=epoch) is None
    assert base.id not in {v27.id, v29.id, plain.id}


def test_year_policies_wiring_baseline_until_scheduled_and_2026_never_changes(context):
    from types import SimpleNamespace
    from app.leave_year_policy import YearPolicies
    db, admin, _s, auth, _r, _p = context
    request = SimpleNamespace(session={'admin_session_id': auth['session_id'], 'admin_session_version': auth['session_version']},
                              state=SimpleNamespace(restore_epoch=auth['expected_epoch']))
    adm = SimpleNamespace(id=auth['actor_id'])
    none = YearPolicies(db, request, adm)
    assert [none.for_year(y) for y in (2025, 2026, 2027, 2040)] == [OWNER_DEFAULT_POLICY] * 4
    base = persist_policy_version(db, policy=OWNER_DEFAULT_POLICY, reason='Synthetic base', **auth)
    new = replace(OWNER_DEFAULT_POLICY, tier30_by_insurance_years=False)
    persist_policy_version(db, policy=new, reason='Synthetic 2028', effective_from_year=2028, **auth)
    some = YearPolicies(db, request, adm)
    assert some.for_year(2026) == OWNER_DEFAULT_POLICY and some.for_year(2027) == OWNER_DEFAULT_POLICY
    assert some.for_year(2028) == new and some.for_year(2035) == new
    assert base.effective_from_year is None
