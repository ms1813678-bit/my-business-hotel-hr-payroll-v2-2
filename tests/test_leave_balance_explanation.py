from datetime import date
from decimal import Decimal
from sqlalchemy import select,func
from app.leave_balance_explanation import explain_selected_balance
from app.models import LeaveBalanceTransaction,AuditLog,LeaveType
from tests.test_leave_source_reconciliation import setup_source
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_department_workbook_store import context  # noqa


def test_held_released_usage_ledger_never_double_counted(history_context):
    db,e,args=setup_source(history_context,end=date(2026,3,31))
    kind=db.scalar(select(LeaveType).where(LeaveType.code=='annual'))
    db.add(LeaveBalanceTransaction(employee_id=e.id,leave_type_id=kind.id,transaction_type='adjustment',days_delta=Decimal('-2.5'),reason='Synthetic debt',created_by='synthetic'));db.flush()
    before=[db.scalar(select(func.count()).select_from(m)) for m in (LeaveBalanceTransaction,AuditLog)]
    held=explain_selected_balance(db,release_evaluated_on=date(2026,3,31),**args)
    released=explain_selected_balance(db,release_evaluated_on=date(2026,4,1),**args)
    a=next(r for r in held.rows if r.code=='A');b=next(r for r in released.rows if r.code=='A')
    # Mo 4 Dec 2026 20:55: a 25 February hire releases on 1 March, so both evaluation dates see the year released.
    # What the explanation must never do is count the released days twice against the ledger.
    assert a.held_earned==0 and a.released_earned==a.earned
    assert b.held_earned==0 and b.released_earned==b.earned
    assert a.registered_usage==b.registered_usage==1
    assert a.legacy_ledger_separate==b.legacy_ledger_separate==Decimal('-2.5')
    assert a.released_scenario==b.released_scenario==b.earned_scenario
    assert b.current_balance is None and b.available_balance is None
    assert not held.posting_allowed and not b.netting_allowed
    assert [db.scalar(select(func.count()).select_from(m)) for m in (LeaveBalanceTransaction,AuditLog)]==before


def test_linked_use_candidate_visible_without_netting_or_double_debit(history_context):
    from app.models import LeaveRecord,LeaveRegisterEntry
    db,e,args=setup_source(history_context)
    kind=db.scalar(select(LeaveType).where(LeaveType.code=='annual'))
    record=LeaveRecord(employee_id=e.id,leave_type_id=kind.id,start_date=date(2026,2,28),end_date=date(2026,2,28),calendar_days=1,charged_days=Decimal(1),reason='Synthetic linked',status='confirmed',created_by='synthetic')
    db.add(record);db.flush()
    day=db.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id==e.id,LeaveRegisterEntry.work_date==date(2026,2,28)))
    day.leave_record_id=record.id
    db.add(LeaveBalanceTransaction(employee_id=e.id,leave_type_id=kind.id,leave_record_id=record.id,transaction_type='leave_use',days_delta=Decimal(-1),reason='Synthetic linked',created_by='synthetic'));db.flush()
    result=explain_selected_balance(db,release_evaluated_on=date(2026,2,28),**args)
    a=next(r for r in result.rows if r.code=='A')
    assert a.registered_usage==1 and a.legacy_ledger_separate==-1
    assert len(a.overlap_candidates)==1 and len(result.all_overlap_candidates)==1
    assert a.overlap_candidates[0].state=='explicit_link_candidate_not_reconciled'
    assert a.available_balance is None and a.current_balance is None
    assert a.released_scenario==Decimal('7.2500000000000001')
    assert not a.netting_allowed


def test_cancelled_linked_raw_usage_kept_but_verified_total_unknown(history_context):
    from app.models import LeaveRecord,LeaveRegisterEntry
    db,e,args=setup_source(history_context)
    kind=db.scalar(select(LeaveType).where(LeaveType.code=='annual'))
    record=LeaveRecord(employee_id=e.id,leave_type_id=kind.id,start_date=date(2026,2,28),end_date=date(2026,2,28),calendar_days=1,charged_days=Decimal(1),reason='Synthetic cancelled conflict',status='cancelled',created_by='synthetic')
    db.add(record);db.flush()
    day=db.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id==e.id,LeaveRegisterEntry.work_date==date(2026,2,28)))
    day.leave_record_id=record.id
    for typ,amount in [('leave_use',Decimal(-1)),('leave_reversal',Decimal(1))]:
        db.add(LeaveBalanceTransaction(employee_id=e.id,leave_type_id=kind.id,leave_record_id=record.id,transaction_type=typ,days_delta=amount,reason='Synthetic cancelled',created_by='synthetic'))
    db.flush()
    result=explain_selected_balance(db,release_evaluated_on=date(2026,2,28),**args)
    a=next(r for r in result.rows if r.code=='A')
    assert a.registered_usage==1 and a.nonconflicting_raw_usage is None
    assert a.legacy_ledger_separate==0 and a.current_balance is None
    assert a.overlap_candidates[0].state=='cancelled_record_requires_review'

def test_the_page_says_which_month_a_linked_retroactive_record_was_about(history_context):
    """The balance explanation shows a moved record with the month it was really about (16 Dec 2026)."""
    from app.leave_balance_explanation_routes import retroactive_months_for
    from app.models import LeaveRecord

    db, e, args = setup_source(history_context, end=date(2026, 3, 31))
    kind = db.scalar(select(LeaveType).where(LeaveType.code == 'annual'))
    record = LeaveRecord(employee_id=e.id, leave_type_id=kind.id, start_date=date(2026, 3, 2),
                         end_date=date(2026, 3, 2), calendar_days=1, charged_days=Decimal('1'),
                         reason='Synthetic retroactive entry', status='confirmed', created_by='synthetic',
                         retroactive_for_month=date(2026, 1, 1))
    db.add(record)
    db.flush()
    result = explain_selected_balance(db, release_evaluated_on=date(2026, 3, 31), **args)
    assert record.id in [c.leave_record_id for c in result.all_overlap_candidates], "the record must be a candidate"
    assert retroactive_months_for(db, result) == {record.id: date(2026, 1, 1)}
    record.retroactive_for_month = None
    db.flush()
    assert retroactive_months_for(db, result) == {}, "an ordinary entry carries no label"

def test_the_page_itself_says_which_month_a_linked_retroactive_record_was_about():
    """The rendered page, not just the mapping: the linked record carries the month it was really about, in the page's
    own language, and an ordinary record carries nothing (16 Dec 2026)."""
    from datetime import date as _date
    from types import SimpleNamespace

    from app.main import templates

    def render(language, months):
        candidate = SimpleNamespace(leave_record_id=7, state='explicit_link_candidate_not_reconciled',
                                    ledger_ids=(), register_ids=(), issues=(), evidence_sha256='x')
        result = SimpleNamespace(all_overlap_candidates=(candidate,), rows=(), earned_through=None,
                                 release_evaluated_on=None, source_digest='x')
        return templates.env.get_template('leave_balance_explanation.html').render(
            request=SimpleNamespace(state=SimpleNamespace(language=language), url=SimpleNamespace(path='/x')),
            admin='a', csrf_token='t', selection_id='s' * 64, month='', months=[],
            employee=SimpleNamespace(code='E1', full_name='X'), result=result, submitted={},
            retroactive_months=months, issue_labels={})

    arabic = render('ar', {7: _date(2026, 11, 1)})
    assert 'بأثر رجعي عن شهر' in arabic and 'نوفمبر 2026' in arabic, arabic[-600:]
    # The other two languages are pinned where they are read from: the catalog entries in test_leave_routes.
    plain = render('ar', {})
    assert 'بأثر رجعي عن شهر' not in plain, 'an ordinary entry carries no label'

def test_a_row_with_an_unknown_scenario_renders_instead_of_breaking_the_page():
    """`earned_scenario < 0` on a None value is a template error and the page answered 500 (review D9, 16 Dec 2026)."""
    from types import SimpleNamespace

    from app.main import templates

    row = SimpleNamespace(code='A', selected_opening=None, earned=None, released_earned=None, held_earned=None,
                          registered_usage=None, earned_scenario=None, released_scenario=None,
                          legacy_ledger_separate=None, nonconflicting_raw_usage=None, unresolved_reasons=(),
                          overlap_candidates=(), ledger_row_ids=())
    result = SimpleNamespace(rows=(row,), all_overlap_candidates=(), earned_through=None,
                             release_evaluated_on=None, source_digest='x')
    page = templates.env.get_template('leave_balance_explanation.html').render(
        request=SimpleNamespace(state=SimpleNamespace(language='ar'), url=SimpleNamespace(path='/x')),
        admin='a', csrf_token='t', selection_id='s' * 64, month='', months=[],
        employee=SimpleNamespace(code='E1', full_name='X'), result=result, submitted={},
        retroactive_months={}, issue_labels={})
    assert 'غير معروف' in page, 'an unknown figure says so instead of breaking the page'
    assert 'توجد قيمة سالبة' not in page, 'no negative-value sentence for a value that is not known'
