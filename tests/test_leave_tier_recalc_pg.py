"""2026 tier recalculation review (Mo's answer 2 to question 9): read-only preview, immutable batch,
per-employee HR manager decision, application only through the month correction. Real PG, synthetic data only."""
from calendar import monthrange
from dataclasses import replace
from datetime import date
from fractions import Fraction

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.leave_workflow import leave_balance
from app.leave_month_earning import apply_month_earning, review_month_earning
from app.leave_tier_recalc import RecalcRefused, compute_impact, create_batch, decide_employee, read_batch, reported
from app.models import (AdminAccount, AuditLog, BackupRun, LeaveBalanceTransaction, LeaveMonthClose, LeaveMonthCorrection,
                        LeaveRecalcDecision, LeaveRecalcItem, LeaveRegisterEntry, LeaveType, utcnow)
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_month_earning_day_exact_pg import build, clock_in_2028  # noqa

OLD = Fraction(7, 4)                                         # whole-month rule: tier 21 for all 31 days of May
NEW = Fraction(14, 31) * Fraction(15, 12) + Fraction(17, 31) * Fraction(21, 12)   # day exact: 15 until day 14, 21 from day 15


def post_legacy(db, args, month):
    selection = args(month)
    review = review_month_earning(db, **selection)
    apply_month_earning(db, operation_id=('a' if month.month == 5 else 'b') * 64, reviewed_digest=review['reviewed_digest'],
        human_confirmed=True, reason='Synthetic legacy post', **selection)


@pytest.fixture
def world(history_context, monkeypatch):
    db, _actor, auth, fact = history_context
    employee, args, mark = build(db, auth, fact, date(2025, 5, 15), date(2026, 5, 1))
    for n in range(5, 31):                                    # the helper's register stops on 4 June; complete June
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 6, n), code='', source='reviewed-return',
                                  recorded_by='synthetic'))
    db.flush()
    import app.leave_month_earning as module
    real = module.resolve_workbook_tiers

    def whole_month(**kwargs):
        evidence = real(**kwargs)
        segments = {key: ((evidence.tiers[key], 1, monthrange(key[1].year, key[1].month)[1]),) for key in evidence.segments}
        return replace(evidence, segments=segments)
    monkeypatch.setattr(module, 'resolve_workbook_tiers', whole_month)
    post_legacy(db, args, date(2026, 5, 1))
    post_legacy(db, args, date(2026, 6, 1))
    monkeypatch.setattr(module, 'resolve_workbook_tiers', real)
    kinds = {c: db.scalar(select(LeaveType.id).where(LeaveType.code == host))
             for c, host in {'A': 'annual', 'W': 'weekly_rest', 'H': 'official_holiday'}.items()}
    return db, employee, auth, mark, kinds


def rows_of(db, auth):
    return compute_impact(db, year=2026, **auth)


def ledger(db):
    return db.scalar(select(func.count()).select_from(LeaveBalanceTransaction))


def test_preview_is_read_only_and_reports_only_the_month_with_a_tier_change_day(world):
    db, e, auth, _mark, kinds = world
    before = (ledger(db), db.scalar(select(func.count()).select_from(AuditLog)), Fraction(leave_balance(db, e.id, kinds['A'])))
    rows = rows_of(db, auth)
    assert {r['month_start']: r['state'] for r in rows} == {date(2026, 5, 1): 'actionable', date(2026, 6, 1): 'unaffected'}
    may = reported(rows)[0]
    assert Fraction(may['old']) == OLD and Fraction(may['new']) == NEW and Fraction(may['delta']) == NEW - OLD
    assert (may['switch_day'], may['tier_from'], may['tier_to']) == (15, 15, 21)
    assert len(reported(rows)) == 1
    assert (ledger(db), db.scalar(select(func.count()).select_from(AuditLog)), Fraction(leave_balance(db, e.id, kinds['A']))) == before


def test_batch_is_immutable_idempotent_and_changes_no_balance(world):
    db, e, auth, _mark, kinds = world
    balance = Fraction(leave_balance(db, e.id, kinds['A']))
    batch = create_batch(db, year=2026, **auth)
    assert create_batch(db, year=2026, **auth).id == batch.id
    assert db.scalar(select(func.count()).select_from(LeaveRecalcItem)) == 1
    assert Fraction(leave_balance(db, e.id, kinds['A'])) == balance
    _batch, items, decisions = read_batch(db, batch.id)
    assert len(items) == 1 and decisions == {} and items[0].state == 'actionable'
    for sql in ("UPDATE leave_recalc_items SET new_amount = '1/1'", 'DELETE FROM leave_recalc_batches', 'TRUNCATE leave_recalc_batches, leave_recalc_items, leave_recalc_decisions'):
        with pytest.raises(DBAPIError, match='immutable'):
            with db.begin_nested():
                db.execute(text(sql))


def test_nothing_to_review_when_no_month_has_a_tier_change_day(history_context, monkeypatch):
    db, _actor, auth, fact = history_context
    _e, args, _mark = build(db, auth, fact, date(2025, 5, 15), date(2026, 6, 1))
    post_legacy(db, args, date(2026, 6, 1))
    with pytest.raises(RecalcRefused) as caught:
        create_batch(db, year=2026, **auth)
    assert caught.value.code == 'nothing_to_review'


def test_accept_applies_only_through_the_month_correction_and_keeps_the_original(world):
    db, e, auth, _mark, kinds = world
    original = [(r.id, r.source_operation_key, r.exact_numerator, r.exact_denominator)
                for r in db.scalars(select(LeaveBalanceTransaction).order_by(LeaveBalanceTransaction.id))]
    balance = Fraction(leave_balance(db, e.id, kinds['A']))
    batch = create_batch(db, year=2026, **auth)
    outcome = decide_employee(db, batch_id=batch.id, employee_id=e.id, decision='accepted', reason='Reviewed by HR manager', **auth)
    assert [(o[1], o[2]) for o in outcome] == [('applied', None)]
    assert Fraction(leave_balance(db, e.id, kinds['A'])) == balance + (NEW - OLD)
    after = [(r.id, r.source_operation_key, r.exact_numerator, r.exact_denominator)
             for r in db.scalars(select(LeaveBalanceTransaction).order_by(LeaveBalanceTransaction.id))]
    assert after[:len(original)] == original and len(after) == len(original) + 2        # reversal + replacement only
    assert db.scalar(select(func.count()).select_from(LeaveMonthCorrection)) == 1
    decision = db.scalar(select(LeaveRecalcDecision))
    assert (decision.decision, decision.outcome) == ('accepted', 'applied') and len(decision.operation_id) == 64
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == 'leave_tier_recalc_applied')) == 1
    with pytest.raises(RecalcRefused) as caught:                                          # replay changes nothing
        decide_employee(db, batch_id=batch.id, employee_id=e.id, decision='accepted', reason='Again', **auth)
    assert caught.value.code == 'nothing_pending' and len(after) == ledger(db)
    assert rows_of(db, auth)[0]['state'] == 'nodiff'                                      # a new preview shows it settled


def test_reject_records_the_decision_and_leaves_the_balance(world):
    db, e, auth, _mark, kinds = world
    balance, rows = Fraction(leave_balance(db, e.id, kinds['A'])), ledger(db)
    batch = create_batch(db, year=2026, **auth)
    decide_employee(db, batch_id=batch.id, employee_id=e.id, decision='rejected', reason='Keep as posted', **auth)
    assert (Fraction(leave_balance(db, e.id, kinds['A'])), ledger(db)) == (balance, rows)
    decision = db.scalar(select(LeaveRecalcDecision))
    assert (decision.decision, decision.outcome, decision.operation_id) == ('rejected', 'none', None)
    assert db.scalar(select(func.count()).select_from(LeaveMonthCorrection)) == 0


def test_changed_evidence_after_the_batch_is_stale_and_applies_nothing(world):
    db, e, auth, mark, kinds = world
    batch = create_batch(db, year=2026, **auth)
    mark(date(2026, 5, 20), 'U')                                                          # unpaid day after the batch was made
    rows = ledger(db)
    outcome = decide_employee(db, batch_id=batch.id, employee_id=e.id, decision='accepted', reason='Reviewed', **auth)
    assert [(o[1], o[2]) for o in outcome] == [('stale', 'evidence_changed')]
    assert ledger(db) == rows and db.scalar(select(func.count()).select_from(LeaveMonthCorrection)) == 0
    assert db.scalar(select(LeaveRecalcDecision.outcome)) == 'stale'


def test_closed_month_is_blocked_in_a_new_preview_and_never_applied_from_an_old_batch(world):
    db, e, auth, _mark, kinds = world
    batch = create_batch(db, year=2026, **auth)
    backup = BackupRun(backup_type='manual', status='success', archive_path='synthetic-only', size_bytes=1, initiated_by='synthetic')
    db.add(backup); db.flush()
    db.add(LeaveMonthClose(year=2026, month=5, backup_run_id=backup.id, closed_by='synthetic', closed_at=utcnow(), policy_snapshot_json='{}'))
    db.flush()
    assert rows_of(db, auth)[0]['state'] == 'blocked' and rows_of(db, auth)[0]['reason'] == 'closed_month'
    rows = ledger(db)
    outcome = decide_employee(db, batch_id=batch.id, employee_id=e.id, decision='accepted', reason='Reviewed', **auth)
    assert [(o[1], o[2]) for o in outcome] == [('stale', 'closed_month')]
    assert ledger(db) == rows


def test_only_the_hr_manager_role_may_preview_create_or_decide(world):
    db, e, auth, _mark, _kinds = world
    batch = create_batch(db, year=2026, **auth)
    account = db.get(AdminAccount, auth['actor_id'])
    account.role = 'assistant_manager'
    db.flush()
    for call in (lambda: compute_impact(db, year=2026, **auth), lambda: create_batch(db, year=2026, **auth),
                 lambda: decide_employee(db, batch_id=batch.id, employee_id=e.id, decision='accepted', reason='x', **auth)):
        with pytest.raises(ValueError, match='authorized session'):      # the shared write guard already requires system_admin
            call()
    assert db.scalar(select(func.count()).select_from(LeaveRecalcDecision)) == 0


def test_a_month_already_posted_day_exact_is_skipped(history_context):
    db, _actor, auth, fact = history_context
    _e, args, _mark = build(db, auth, fact, date(2025, 5, 15), date(2026, 5, 1))
    selection = args(date(2026, 5, 1))
    review = review_month_earning(db, **selection)
    assert review['plan']['tier_rule'] == 'day_exact_v1'
    apply_month_earning(db, operation_id='a' * 64, reviewed_digest=review['reviewed_digest'], human_confirmed=True,
        reason='Synthetic day exact', **selection)
    assert [r['state'] for r in rows_of(db, auth)] == ['skip']


def test_a_single_segment_receipt_has_no_switch_day_and_does_not_raise():
    """A receipt written before the ten-year preview fix carries one segment with the day-exact marker (H1/H2)."""
    from app.leave_tier_recalc import switch_day
    assert switch_day([(30, 1, 31)]) is None
    assert switch_day([(15, 1, 14), (21, 15, 31)]) == 15

def test_a_day_exact_receipt_with_no_runs_is_blocked_not_a_crash(monkeypatch):
    """`segments[0]` on an empty list raised IndexError and the page answered 500 (review I12, 16 Dec 2026)."""
    import json
    from types import SimpleNamespace

    import app.leave_tier_recalc as recalc

    receipt = SimpleNamespace(employee_id=1, month_start=date(2026, 5, 1), selection_id='s' * 64, result_digest='d',
                              source_json=json.dumps({'evaluated_on': '2026-06-01',
                                                      'current_insurance_years': [], 'age_evaluation_dates': []}))
    monkeypatch.setattr(recalc, '_gates', lambda db, employee_id, month_start: None)
    monkeypatch.setattr(recalc, 'review_month_earning',
                        lambda *args, **kwargs: {'plan': {'tier_rule': recalc.MARKER, 'tier_segments': []}})
    row = recalc._recompute(None, receipt, {}, {})
    assert row['state'] == 'blocked', row
    assert row['reason'] == 'cannot_recompute', row
