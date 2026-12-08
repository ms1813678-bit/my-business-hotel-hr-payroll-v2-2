"""Item 4ت (synthetic data only): one full payroll month on real PostgreSQL, every number checked
against a hand calculation written here, not taken from the app, then the lock rules after approval.

October 2026 has 31 days. Hand arithmetic (all amounts in EGP):
E1 basic 6000, paid advance 1000, reward 300, sanction 200            -> 6000+300-1000-200 = 5100.00
E2 basic 4500, attendance 200, performance 600, occupancy 150, other 50,
   absence 2 days = 4500/31*2 = 290.32, insurance 180, tax 75, other deduction 25
   gross 4500+200+600+150+50 = 5500; deductions 290.32+180+75+25 = 570.32 -> 4930.00
E3 basic 1000, other deduction 1400: 1000-1400 = -400 -> net 0.00, 400.00 carried to November
E4 hired 21 Oct, basic 3100: 11 days of 31 = 3100/31*11 = 1100.00
Run total 5100.00 + 4930.00 + 0.00 + 1100.00 = 11130.00.
November: E3 starts with 400.00 carried in deduction, basic 1000 -> net 600.00.
"""
from datetime import date, datetime
from decimal import Decimal as D

from sqlalchemy import select

from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401


def _seed(c):
    from app.models import (AttendanceImportBatch, AttendanceMonth, Employee, EmployeeServicePeriod)
    now = datetime.utcnow()
    with c.factory() as db:
        e1 = db.scalar(select(Employee))
        dep = e1.department_id
        out = {"E1": e1.id}
        for key, code, salary, hire in (("E2", "MY-PG-0002", "4500.00", date(2026, 10, 1)),
                                        ("E3", "MY-PG-0003", "1000.00", date(2026, 10, 1)),
                                        ("E4", "MY-PG-0004", "3100.00", date(2026, 10, 21))):
            e = Employee(code=code, full_name="Synthetic " + key, department_id=dep, position="p",
                         hire_date=hire, status="active", basic_salary=D(salary), daily_hours=D("8"))
            db.add(e); db.flush()
            db.add(EmployeeServicePeriod(employee_id=e.id, start_date=hire, end_date=None,
                                         start_reason="synthetic"))
            out[key] = e.id
        ps, pe = date(2026, 11, 1), date(2026, 11, 30)
        b = [AttendanceImportBatch(source_type=t, period_start=ps, period_end=pe,
                                   original_filename=f"n{t}.xlsx", file_sha256=ch * 64, uploaded_by="pg-admin",
                                   status="approved", row_count=1, issue_count=0)
             for t, ch in (("program_report", "c"), ("fingerprint", "d"))]
        db.add_all(b); db.flush()
        db.add(AttendanceMonth(period_start=ps, period_end=pe, program_import_batch_id=b[0].id,
                               fingerprint_import_batch_id=b[1].id, status="approved", created_by="pg-admin",
                               approved_by="pg-admin", approved_at=now, approval_reason="synthetic"))
        db.commit()
    return out


def _post(c, url, tok, **data):
    return c.post(url, data={"csrf_token": tok, **data}, follow_redirects=False)


def test_full_october_month_matches_hand_calculation_then_locks_and_carries(pgapp):
    from app.models import PayrollItem, PayrollPayment, PayrollRun
    c = pgapp; _login(c)
    ids = _seed(c)
    tok = _csrf(c.get("/payroll"))
    r = _post(c, "/payroll", tok, year="2026", month="10")
    run_id = int(r.headers["location"].rsplit("/", 1)[1])
    with c.factory() as db:
        items = {i.employee_id: i for i in db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))}
        assert len(items) == 4
        item = {k: items[v].id for k, v in ids.items()}
        assert items[ids["E1"]].net_pay == D("5100.00")
        assert items[ids["E4"]].base_salary == D("1100.00") and items[ids["E4"]].net_pay == D("1100.00")
    r = _post(c, f"/payroll/items/{item['E2']}/update", tok, attendance_bonus="200", performance_bonus="600",
              occupancy_bonus="150", other_bonus="50", absence_days="2", insurance_share="180", taxes="75",
              other_deductions="25")
    assert "error" not in r.headers["location"]
    r = _post(c, f"/payroll/items/{item['E3']}/update", tok, other_deductions="1400")
    assert "error" not in r.headers["location"]
    with c.factory() as db:
        e2 = db.get(PayrollItem, item["E2"]); e3 = db.get(PayrollItem, item["E3"])
        assert (e2.absence_deduction, e2.net_pay) == (D("290.32"), D("4930.00"))
        assert (e3.net_pay, e3.carried_out_amount) == (D("0.00"), D("400.00"))
    # a negative or unknown field never changes a number
    assert "error" in _post(c, f"/payroll/items/{item['E2']}/update", tok, taxes="-1").headers["location"]
    # approve, then the hard lock: no edit after approval and no reopen route
    assert _post(c, f"/payroll/runs/{run_id}/approve", tok).status_code == 303
    with c.factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"
    assert "error" in _post(c, f"/payroll/items/{item['E2']}/update", tok, taxes="1").headers["location"]
    assert _post(c, f"/payroll/runs/{run_id}/reopen", tok, reason="x").status_code in (404, 405)
    assert _post(c, f"/payroll/runs/{run_id}/close", tok).status_code == 303
    with c.factory() as db:
        run = db.get(PayrollRun, run_id)
        assert run.status == "closed"
        nets = {k: db.get(PayrollItem, item[k]).net_pay for k in item}
        assert nets == {"E1": D("5100.00"), "E2": D("4930.00"), "E3": D("0.00"), "E4": D("1100.00")}
        assert sum(nets.values()) == D("11130.00")
    assert "error" in _post(c, f"/payroll/items/{item['E2']}/update", tok, taxes="1").headers["location"]
    assert _post(c, f"/payroll/runs/{run_id}/reopen", tok, reason="x").status_code in (404, 405)
    # payments: split, over-payment refused, correction keeps the original record. The net is a whole pound,
    # so the second payment that exactly clears it is 930.00 and one piastre more is refused.
    assert "error" not in _post(c, f"/payroll/items/{item['E2']}/payments", tok, amount="4000.00",
                                paid_date="2026-11-05", method="cash", reference="a").headers["location"]
    assert "error" in _post(c, f"/payroll/items/{item['E2']}/payments", tok, amount="930.01",
                            paid_date="2026-11-05", method="cash", reference="b").headers["location"]
    assert "error" not in _post(c, f"/payroll/items/{item['E2']}/payments", tok, amount="930.00",
                                paid_date="2026-11-06", method="bank_transfer", reference="c").headers["location"]
    with c.factory() as db:
        pays = db.scalars(select(PayrollPayment).where(PayrollPayment.payroll_item_id == item["E2"])
                          .order_by(PayrollPayment.id)).all()
        assert [p.amount for p in pays] == [D("4000.00"), D("930.00")]
        first = pays[0].id
    assert "error" not in _post(c, f"/payroll/payments/{first}/correct", tok, corrected_amount="3900.00",
                                reason="typo").headers["location"]
    with c.factory() as db:
        pays = db.scalars(select(PayrollPayment).where(PayrollPayment.payroll_item_id == item["E2"])
                          .order_by(PayrollPayment.id)).all()
        assert len(pays) == 3 and pays[0].superseded_by_payment_id == pays[2].id
        assert pays[2].correction_of_id == pays[0].id and pays[2].correction_reason == "typo"
        active = sum(p.amount for p in pays if p.superseded_by_payment_id is None)
        assert active == D("4830.00")
        assert db.get(PayrollItem, item["E2"]).net_pay == D("4930.00")  # the closed month is unchanged
    # November: the 400.00 carried deduction appears and the hand figure is 1000-400 = 600.00
    tok = _csrf(c.get("/payroll"))
    r = _post(c, "/payroll", tok, year="2026", month="11")
    assert "error" not in r.headers["location"]
    with c.factory() as db:
        nov = db.scalar(select(PayrollRun).where(PayrollRun.period_start == date(2026, 11, 1)))
        n3 = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == nov.id,
                                                 PayrollItem.employee_id == ids["E3"]))
        assert (n3.carried_in_deduction, n3.net_pay) == (D("400.00"), D("600.00"))
