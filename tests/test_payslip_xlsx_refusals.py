"""The workbook refuses what the printed payslip refuses.

Main, 10 Dec 2026: `/payslip.xlsx` caught neither refusal, so a record the PDF refuses reached HR as a server error,
and the workbook itself printed a page whose lines do not sum to its stored net. Both files answer the same two
sentences with the same 409 now. Synthetic data only.
"""
from datetime import datetime, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.models import Employee, PayrollItem, PayrollRun
from app.payslip import PayslipAdvanceScheduleMismatch, PayslipDoesNotAddUpError, build_payslip_xlsx
from tests.test_payslip import approve_register_marks, client, factory, login  # noqa: F401
from tests.test_payslip_advance_installments import _advance, db  # noqa: F401

UNPAID = (D("0"), D("0"), "unpaid")


def _build(run, item):
    return build_payslip_xlsx(run, item, UNPAID, datetime.now(timezone.utc))


def test_a_schedule_that_disagrees_with_the_deduction_refuses_the_workbook(db):  # noqa: F811
    session, employee, run, item = db
    _advance(session, employee, [D("300"), D("300")], run=run)   # 300 applied, 500 deducted on the item
    with pytest.raises(PayslipAdvanceScheduleMismatch):
        _build(run, item)


def test_a_net_the_lines_do_not_add_up_to_refuses_the_workbook(db):  # noqa: F811
    session, employee, run, item = db
    item.net_pay = D("5000")       # the printed lines say 6,000 - 500 = 5,500
    session.flush()
    with pytest.raises(PayslipDoesNotAddUpError):
        _build(run, item)


def test_one_pound_of_rounding_still_prints(db):  # noqa: F811
    session, employee, run, item = db
    item.net_pay = D("5500.5")     # prints 5,501 beside lines adding to 5,500: one pound, absorbed
    session.flush()
    assert _build(run, item)[:2] == b"PK"


def test_the_workbook_is_served_and_never_cached(client):  # noqa: F811
    approve_register_marks(client.test_session_factory)
    login(client)
    response = client.get("/payroll/runs/1/items/1/payslip.xlsx")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.content[:2] == b"PK"


def test_both_files_answer_the_same_409_for_a_schedule_that_disagrees(client):  # noqa: F811
    approve_register_marks(client.test_session_factory)
    login(client)
    with client.test_session_factory() as session:
        run = session.scalar(select(PayrollRun))
        item = session.scalar(select(PayrollItem))
        item.advance_deduction = D("500")      # the plan applied to this run takes 300
        session.flush()
        _advance(session, session.get(Employee, item.employee_id), [D("300"), D("300")], run=run)
        session.commit()
    for path in ("payslip.pdf", "payslip.xlsx"):
        response = client.get(f"/payroll/runs/1/items/1/{path}")
        assert response.status_code == 409, (path, response.status_code, response.text[:200])
        assert "أقساط السلفة المجدولة" in response.json()["detail"], path


def test_both_files_answer_the_same_409_for_a_net_the_lines_do_not_reach(client):  # noqa: F811
    approve_register_marks(client.test_session_factory)
    login(client)
    with client.test_session_factory() as session:
        session.scalar(select(PayrollItem)).net_pay = D("5000")   # the lines say 6,050
        session.commit()
    for path in ("payslip.pdf", "payslip.xlsx"):
        response = client.get(f"/payroll/runs/1/items/1/{path}")
        assert response.status_code == 409, (path, response.status_code, response.text[:200])
        assert "السجل محتاج إعادة حساب" in response.json()["detail"], path
