"""The leave sheet says when a grant the engine could not prove is waiting for HR.

Item 15 (Main, 9 Dec 2026): a lower balance with no explanation is worse than the number itself, so both notice branches are
proven through the real route (GET /forms/leave) instead of by calling the helper.

Scope, stated so nobody reads more into it: these tests run on the SQLite route with `expiry_aware_balance` replaced by a
dict, so they prove the route reads the engine's result and that the sheet renders each notice - they do not prove the
engine. The engine's own behaviour on PostgreSQL (one read posts the due expiries, the second read posts nothing new and
returns the same numbers) is measured separately against the real database.
"""
import re
from datetime import date
from decimal import Decimal

import pytest

from app.models import Department, Employee, LeaveBalanceTransaction, LeaveRecord, LeaveType
from tests.test_forms_screens import forms_client, login  # noqa: F401


@pytest.fixture()
def draft_with_balance(forms_client):  # noqa: F811
    with forms_client.factory() as db:
        dept = db.query(Department).first() or Department(name="Housekeeping")
        db.add(dept); db.flush()
        emp = Employee(code="NX1", full_name="Notice Case", department_id=dept.id, position="Receptionist",
                       hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"),
                       daily_hours=Decimal("8"))
        annual = LeaveType(code="annual_nx", name_ar="سنوية", name_en="Annual", is_paid=True, tracks_balance=True)
        db.add_all([emp, annual]); db.flush()
        db.add(LeaveBalanceTransaction(employee_id=emp.id, leave_type_id=annual.id, transaction_type="opening",
                                       days_delta=Decimal("21"), reason="opening", created_by="t"))
        draft = LeaveRecord(employee_id=emp.id, leave_type_id=annual.id, start_date=date(2026, 12, 10),
                            end_date=date(2026, 12, 12), calendar_days=3, charged_days=Decimal("3"),
                            reason="سفر", status="draft", created_by="t")
        db.add(draft); db.commit()
        return forms_client, draft.id


def _sheet(client, draft_id):
    login(client)
    response = client.get(f"/forms/leave?leave_id={draft_id}")
    assert response.status_code == 200, response.text
    return response.text


def test_a_grant_waiting_for_hr_is_named_on_the_sheet(draft_with_balance, monkeypatch):
    client, draft_id = draft_with_balance
    monkeypatch.setattr("app.forms_routes.expiry_aware_balance", lambda db, **kw: dict(
        balance=Decimal("21"), needs_review=[{"refused": "Grant has no recorded window end; needs HR review."}],
        posted=[], pass_failed=None))
    body = _sheet(client, draft_id)
    assert re.search(r"فيه 1 منحة منتهية محتاجة مراجعة HR", body)


def test_a_sheet_that_is_still_preparing_prints_the_message_and_no_number(draft_with_balance, monkeypatch):
    """The one thing the employee must never see: a number while the pass is still running.

    The stub proves the route and the render only; that the read path really waits and then returns the right number is
    proven on PostgreSQL in tests/test_leave_expiry_balance_read.py.
    """
    client, draft_id = draft_with_balance
    monkeypatch.setattr("app.forms_routes.expiry_aware_balance", lambda db, **kw: dict(
        balance=None, needs_review=[], posted=[], pass_failed=None, preparing=True))
    body = _sheet(client, draft_id)
    assert "جارٍ تجهيز الأرصدة، أعد تحميل الصفحة." in body
    assert "محتاجة مراجعة HR" not in body and "تعذر تشغيل" not in body   # no review warning, no failure wording


def test_a_pass_that_could_not_run_is_named_on_the_sheet(draft_with_balance, monkeypatch):
    client, draft_id = draft_with_balance
    monkeypatch.setattr("app.forms_routes.expiry_aware_balance", lambda db, **kw: dict(
        balance=Decimal("21"), needs_review=[], posted=[], pass_failed="Current date required for due grant exclusion."))
    body = _sheet(client, draft_id)
    assert "تعذر تشغيل مراجعة المنح المنتهية" in body


def test_a_sheet_with_nothing_waiting_carries_no_notice(draft_with_balance, monkeypatch):
    client, draft_id = draft_with_balance
    monkeypatch.setattr("app.forms_routes.expiry_aware_balance", lambda db, **kw: dict(
        balance=Decimal("21"), needs_review=[], posted=[], pass_failed=None))
    body = _sheet(client, draft_id)
    assert "محتاجة مراجعة HR" not in body and "تعذر تشغيل مراجعة المنح" not in body
