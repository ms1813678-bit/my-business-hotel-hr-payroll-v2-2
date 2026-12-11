"""U7: the department adapter reads returned, verified department files, and nothing else.

Real migrated database, transactions always rolled back, synthetic identities.
"""
import json
from datetime import UTC, date, datetime
from hashlib import sha256
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import func, select

from app.db import SessionLocal
from app.department_workbook import ENTRY_SHEET
from app.department_workbook_store import persist_export, prepare_return
from app.models import (
    AdminAccount,
    AdminSession,
    DepartmentWorkbookExport,
    DepartmentWorkbookPreparation,
    LeaveRegisterEntry,
)
from app.restore_lock import read_restore_epoch
from app.threeway_adapter_department import facts_for_month
from tests.test_department_workbook import make_sample

START = date(2026, 5, 1)
END = date(2026, 5, 31)
EARLY = datetime(2026, 5, 2, 9, 0, tzinfo=UTC)
LATE = datetime(2026, 5, 3, 9, 0, tzinfo=UTC)


@pytest.fixture
def db():
    with SessionLocal() as session:
        try:
            yield session
        finally:
            session.rollback()


def _account(db):
    account = AdminAccount(username='synthetic-threeway-department', password_hash='not-a-real-login',
                           role='system_admin', active=True)
    db.add(account)
    db.flush()
    return account


def _export(db, account, name, *, restore_epoch=None, invalidated_at=None):
    row = DepartmentWorkbookExport(id=name, actor_id=account.id, manifest_json='{}', manifest_sha256='0' * 64,
                                   source_digest='a' * 64, restore_epoch=restore_epoch,
                                   created_at=datetime.now(UTC), invalidated_at=invalidated_at)
    db.add(row)
    db.flush()
    return row


def _day(employee_id, work_date, code):
    return {'employee_id': employee_id, 'date': work_date.isoformat(), 'code': code, 'raw_value': code,
            'sheet': ENTRY_SHEET, 'cell': 'C7'}


def _receipt(db, export, rows, *, created_at, evidence_sha256='auto'):
    text = json.dumps(rows, ensure_ascii=False, sort_keys=True)
    digest = sha256(text.encode()).hexdigest()
    receipt = DepartmentWorkbookPreparation(
        export_id=export.id, return_sha256=sha256(text.encode()).hexdigest(), actor_id=export.actor_id,
        evidence_json=text, evidence_sha256=digest if evidence_sha256 == 'auto' else evidence_sha256,
        created_at=created_at)
    db.add(receipt)
    db.flush()
    return receipt


def _filled(payload, cells):
    workbook = load_workbook(BytesIO(payload))
    sheet = workbook[ENTRY_SHEET]
    for cell, value in cells.items():
        sheet[cell] = value
    out = BytesIO()
    workbook.save(out)
    workbook.close()
    return out.getvalue()


def test_p_code_is_a_present_fact(db):
    account = _account(db)
    receipt = _receipt(db, _export(db, account, 'synthetic-export-present'),
                       [_day(101, date(2026, 5, 4), 'P')], created_at=EARLY)
    facts = facts_for_month(db, START, END)
    fact = facts[(101, date(2026, 5, 4))]
    assert fact.source == 'department'
    assert fact.present is True
    assert fact.leave_code is None
    assert fact.evidence_ref == str(receipt.id)


@pytest.mark.parametrize('code', ['A', 'S', 'U', 'H', 'W'])
def test_each_leave_code_is_a_leave_fact(db, code):
    account = _account(db)
    _receipt(db, _export(db, account, 'synthetic-export-leave'),
             [_day(102, date(2026, 5, 5), code)], created_at=EARLY)
    fact = facts_for_month(db, START, END)[(102, date(2026, 5, 5))]
    assert fact.leave_code == code
    assert fact.present is None


def test_blank_day_is_unrecorded(db):
    account = _account(db)
    _receipt(db, _export(db, account, 'synthetic-export-blank'),
             [_day(103, date(2026, 5, 6), 'P'), _day(103, date(2026, 5, 7), None)], created_at=EARLY)
    facts = facts_for_month(db, START, END)
    assert (103, date(2026, 5, 6)) in facts
    assert (103, date(2026, 5, 7)) not in facts


def test_day_outside_the_period_is_not_returned(db):
    account = _account(db)
    _receipt(db, _export(db, account, 'synthetic-export-outside'),
             [_day(104, date(2026, 5, 31), 'P'), _day(104, date(2026, 6, 1), 'A')], created_at=EARLY)
    facts = facts_for_month(db, START, END)
    assert (104, date(2026, 5, 31)) in facts
    assert (104, date(2026, 6, 1)) not in facts


def test_same_file_returned_twice_is_one_receipt_and_one_fact(db):
    account = _account(db)
    session = AdminSession(id='synthetic-threeway-department-session', admin_account_id=account.id)
    db.add(session)
    db.flush()
    auth = {'actor_id': account.id, 'session_id': session.id, 'session_version': account.session_version,
            'expected_epoch': read_restore_epoch(db)}
    payload, manifest = make_sample(START)
    # The register and the receipts are shared tables in a session database, so this test records the state before it
    # acts and asserts what the return added, never an absolute count another file can move.
    register_before = db.scalar(select(func.count()).select_from(LeaveRegisterEntry))
    export = persist_export(db, manifest=manifest, payload=payload, source_digest='a' * 64, **auth)
    returned = _filled(payload, {'C7': 'P', 'D8': 'A'})
    first = prepare_return(db, export_id=export.id, payload=returned, current_source_digest='a' * 64, **auth)
    again = prepare_return(db, export_id=export.id, payload=returned, current_source_digest='a' * 64, **auth)
    assert again.id == first.id
    assert db.scalar(select(func.count()).select_from(DepartmentWorkbookPreparation)
                     .where(DepartmentWorkbookPreparation.export_id == export.id)) == 1
    facts = facts_for_month(db, START, END)
    # Same shared-table rule: assert what this return added, not a month total another file's committed rows move.
    mine = {key: fact for key, fact in facts.items() if fact.evidence_ref == str(first.id)}
    assert set(mine) == {(1, date(2026, 5, 1)), (2, date(2026, 5, 2))}
    assert mine[(1, date(2026, 5, 1))].present is True
    assert mine[(2, date(2026, 5, 2))].leave_code == 'A'
    assert db.scalar(select(func.count()).select_from(LeaveRegisterEntry)) == register_before


def test_newest_return_wins_for_the_same_day(db):
    account = _account(db)
    export = _export(db, account, 'synthetic-export-rereturn')
    _receipt(db, export, [_day(105, date(2026, 5, 8), 'A')], created_at=EARLY)
    newest = _receipt(db, export, [_day(105, date(2026, 5, 8), 'P')], created_at=LATE)
    fact = facts_for_month(db, START, END)[(105, date(2026, 5, 8))]
    assert fact.present is True
    assert fact.evidence_ref == str(newest.id)


def test_blank_in_the_newest_return_withdraws_the_earlier_code(db):
    account = _account(db)
    export = _export(db, account, 'synthetic-export-withdrawn')
    _receipt(db, export, [_day(106, date(2026, 5, 9), 'S')], created_at=EARLY)
    _receipt(db, export, [_day(106, date(2026, 5, 9), None)], created_at=LATE)
    assert (106, date(2026, 5, 9)) not in facts_for_month(db, START, END)


def test_receipt_from_another_restore_epoch_is_not_read(db):
    account = _account(db)
    _receipt(db, _export(db, account, 'synthetic-export-older-epoch', restore_epoch='synthetic-older-epoch'),
             [_day(107, date(2026, 5, 10), 'A')], created_at=EARLY)
    _receipt(db, _export(db, account, 'synthetic-export-current-epoch', restore_epoch=read_restore_epoch(db)),
             [_day(107, date(2026, 5, 11), 'P')], created_at=LATE)
    facts = facts_for_month(db, START, END)
    assert (107, date(2026, 5, 10)) not in facts
    assert (107, date(2026, 5, 11)) in facts


def test_invalidated_export_is_not_read(db):
    account = _account(db)
    _receipt(db, _export(db, account, 'synthetic-export-invalidated', invalidated_at=datetime.now(UTC)),
             [_day(108, date(2026, 5, 12), 'P')], created_at=EARLY)
    assert (108, date(2026, 5, 12)) not in facts_for_month(db, START, END)


def test_unverified_or_changed_evidence_is_not_read(db):
    account = _account(db)
    export = _export(db, account, 'synthetic-export-unverified')
    _receipt(db, export, [_day(109, date(2026, 5, 13), 'P')], created_at=EARLY, evidence_sha256=None)
    _receipt(db, export, [_day(109, date(2026, 5, 14), 'A')], created_at=LATE, evidence_sha256='b' * 64)
    facts = facts_for_month(db, START, END)
    assert (109, date(2026, 5, 13)) not in facts
    assert (109, date(2026, 5, 14)) not in facts
