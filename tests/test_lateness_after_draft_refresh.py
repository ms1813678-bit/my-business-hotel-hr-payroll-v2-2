"""The lateness rules must re-run before approval, not only when the run is created.

The rules run once, in create_payroll_run. A P15 assigned afterwards, a waiver added afterwards, or one more
late event that flips the 9 counter used to leave the stored deduction stale: the draft and the approval kept
the old money, and decision 11 never fired because nothing recomputed. refresh_payroll_figures now re-runs the
rules, so such a change shows up as a changed figure. A figure HR typed is never overwritten.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow as pw
from app.db import Base
from app.lateness_rules import P15
from app.models import (AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, Department, Employee,
                        EmployeeServicePeriod, LatenessPermission, LatenessWaiver, PayrollItem, PayrollRun)
from app.payroll_math import hourly_rate, money

START, END = date(2026, 10, 1), date(2026, 10, 31)
SALARY = Decimal("6200.00")
DAILY_HOURS = Decimal("8")
LATE_DAY = date(2026, 10, 5)


def _rate() -> Decimal:
    return hourly_rate(SALARY, DAILY_HOURS)


def _expected(minutes: int) -> Decimal:
    return money(_rate() * Decimal(minutes) / Decimal(60))


@pytest.fixture()
def draft():
    """A draft October run for one employee with a single 20-minute late arrival and nothing else."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    department = Department(name="D", name_en="D", name_zh="D", active=True)
    db.add(department)
    db.flush()
    employee = Employee(code="E1", full_name="Emp1", department_id=department.id, position="P",
                        hire_date=START, status="active", basic_salary=SALARY, daily_hours=DAILY_HOURS)
    db.add(employee)
    db.flush()
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=START, end_date=None, start_reason="t"))
    db.add(AttendanceDailyRecord(schedule_source="schedule", 
        employee_id=employee.id, work_date=LATE_DAY, status="approved",
        scheduled_start_at=datetime(2026, 10, 5, 8, 0), scheduled_end_at=datetime(2026, 10, 5, 16, 0),
        first_clock_in=datetime(2026, 10, 5, 8, 20), last_clock_out=datetime(2026, 10, 5, 16, 0),
    ))
    batches = []
    for kind in ("program_report", "fingerprint"):
        batch = AttendanceImportBatch(source_type=kind, period_start=START, period_end=END, original_filename=kind,
                                      file_sha256=("a" if kind == "fingerprint" else "b") * 64, uploaded_by="t",
                                      status="approved", row_count=1, issue_count=0)
        db.add(batch)
        batches.append(batch)
    db.flush()
    db.add(AttendanceMonth(period_start=START, period_end=END, program_import_batch_id=batches[0].id,
                           fingerprint_import_batch_id=batches[1].id, status="approved", created_by="t",
                           approved_by="t", approved_at=datetime.utcnow(), approval_reason="t"))
    db.commit()
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    db.commit()
    item = db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)).one()
    yield db, run, item, employee
    db.close()
    engine.dispose()


def _add_p15(db, employee, day=LATE_DAY):
    db.add(LatenessPermission(employee_id=employee.id, work_date=day, month_start=START, kind="late",
                              code=P15, assigned_by="hr", reason=None))
    db.commit()


def _add_waiver(db, employee, day=LATE_DAY):
    db.add(LatenessWaiver(employee_id=employee.id, scope="day", work_date=day, month_start=START,
                          reason="t", waived_by="hr"))
    db.commit()


def test_the_draft_starts_with_the_full_late_deducted(draft):
    db, run, item, _employee = draft
    assert (item.late_minutes, item.early_minutes) == (20, 0)
    assert item.lateness_deduction == _expected(20)
    assert item.lateness_manual is False


def test_a_permission_added_after_the_draft_changes_the_figure(draft):
    db, run, item, employee = draft
    _add_p15(db, employee)
    changed = pw.refresh_payroll_figures(db, run)
    db.flush()
    assert changed == ["E1"]
    # P15 covers 15 of the 20 minutes; the 5 above the limit stay deducted (Mo 15:32).
    assert item.lateness_deduction == _expected(5)
    assert item.late_minutes == 20


def test_a_waiver_added_after_the_draft_changes_the_figure(draft):
    db, run, item, employee = draft
    _add_waiver(db, employee)
    changed = pw.refresh_payroll_figures(db, run)
    db.flush()
    assert changed == ["E1"]
    assert item.lateness_deduction == Decimal("0.00")
    assert item.late_minutes == 20  # the minutes stay visible; only the money is waived


def test_approval_refuses_the_figure_that_changed_after_the_draft(draft, monkeypatch):
    db, run, item, employee = draft
    _add_p15(db, employee)
    monkeypatch.setattr("app.department_file_requirement.require_department_files", lambda *a, **k: None)
    with pytest.raises(pw.PayrollFiguresChangedError) as caught:
        pw.approve_payroll_run(db, run, actor="hr")
    assert caught.value.employees == ["E1"]
    db.flush()
    assert run.status == "draft"          # approval was not done
    assert item.lateness_deduction == _expected(5)   # the refreshed figure is saved for the reviewer


def test_a_reopened_run_takes_the_permission_added_after_it_was_closed(draft):
    db, run, item, employee = draft
    run.status = "reopened"
    db.commit()
    _add_p15(db, employee)
    changed = pw.refresh_payroll_figures(db, run)
    db.flush()
    assert changed == ["E1"] and item.lateness_deduction == _expected(5)


def test_a_typed_figure_is_never_overwritten_by_the_rules(draft):
    db, run, item, employee = draft
    pw.update_payroll_item(db, item, {"lateness_deduction": "5.00"}, actor="hr")
    db.flush()
    assert item.lateness_manual is True
    _add_p15(db, employee)
    changed = pw.refresh_payroll_figures(db, run)
    db.flush()
    assert changed == []
    assert item.lateness_deduction == Decimal("5.00")   # HR's own number stays


def test_an_untouched_month_reports_no_change(draft):
    db, run, item, _employee = draft
    before = item.lateness_deduction
    assert pw.refresh_payroll_figures(db, run) == []
    db.flush()
    assert item.lateness_deduction == before
    assert pw.refresh_payroll_figures(db, run) == []    # idempotent


def test_an_approved_run_is_not_re_run(draft):
    db, run, item, employee = draft
    run.status = "approved"
    db.commit()
    _add_p15(db, employee)
    assert pw.refresh_payroll_figures(db, run) == []
    db.flush()
    assert item.lateness_deduction == _expected(20)


def test_reopening_clears_a_typed_figure_and_the_rules_own_the_item_again(draft):
    """Main, 4 Dec 2026: a typed figure survives waivers, permissions and re-runs, and reopen clears it."""
    db, run, item, _employee = draft
    pw.update_payroll_item(db, item, {"lateness_deduction": "5.00"}, actor="hr")
    db.flush()
    assert item.lateness_manual is True
    run.status = "closed"
    db.commit()
    pw.reopen_payroll_run(db, run, actor="hr", reason="typed the wrong figure")
    db.flush()
    assert run.status == "reopened"
    assert item.lateness_manual is False
    # The reopen itself recomputes lateness (payroll_workflow reopen_payroll_run), so the rules already own the item.
    assert item.lateness_deduction == _expected(20)
    changed = pw.refresh_payroll_figures(db, run)
    db.flush()
    assert changed == []                                 # nothing left for a later refresh to change
    assert item.lateness_deduction == _expected(20)


def test_refresh_after_a_reopen_still_corrects_an_item_that_goes_stale(draft):
    """The empty result above is not the only thing proved: once the rules change, refresh reports and fixes the item."""
    db, run, item, employee = draft
    run.status = "closed"
    db.commit()
    pw.reopen_payroll_run(db, run, actor="hr", reason="rules changed after close")
    db.flush()
    assert item.lateness_deduction == _expected(20)
    _add_p15(db, employee)                                # a P15 assigned after the reopen makes the stored figure stale
    changed = pw.refresh_payroll_figures(db, run)
    db.flush()
    assert changed == ["E1"]
    assert item.lateness_deduction == _expected(5)
    assert pw.refresh_payroll_figures(db, run) == []      # and the corrected figure is stable


def test_typing_the_figure_already_on_screen_does_not_pin(draft):
    """The pin engages only on a different figure, so retyping the same number leaves the rules in charge."""
    db, run, item, employee = draft
    pw.update_payroll_item(db, item, {"lateness_deduction": str(item.lateness_deduction)}, actor="hr")
    db.flush()
    assert item.lateness_manual is False
    _add_p15(db, employee)
    assert pw.refresh_payroll_figures(db, run) == ["E1"]
    db.flush()
    assert item.lateness_deduction == _expected(5)


def test_a_refused_reopen_leaves_no_typed_figure_cleared(draft, monkeypatch):
    """Main, 4 Dec 2026: the clear runs only after the whole run has been validated, never part-way."""
    db, run, item, _employee = draft
    pw.update_payroll_item(db, item, {"lateness_deduction": "5.00"}, actor="hr")
    db.flush()
    assert item.lateness_manual is True
    run.status = "closed"
    item.carried_out_amount = Decimal("10.00")
    db.commit()
    monkeypatch.setattr(pw, "_later_item", lambda db, it, run: object())
    with pytest.raises(ValueError, match="cannot be reopened"):
        pw.reopen_payroll_run(db, run, actor="hr", reason="t")
    db.flush()
    assert item.lateness_manual is True
    assert run.status == "closed"


def test_a_paid_debt_blocks_the_reopen_and_leaves_the_pin_untouched(draft):
    """Main, 4 Dec 2026: drop_debts can refuse after the item check, so the clear must come after it."""
    from app.models import EmployeeDebt, EmployeeDebtPayment
    db, run, item, _employee = draft
    pw.update_payroll_item(db, item, {"lateness_deduction": "5.00"}, actor="hr")
    run.status = "closed"
    debt = EmployeeDebt(employee_id=item.employee_id, payroll_item_id=item.id, amount=Decimal("100.00"),
                        created_by="hr")
    db.add(debt)
    db.flush()
    db.add(EmployeeDebtPayment(debt_id=debt.id, amount=Decimal("10.00"), method="cash", recorded_by="hr"))
    db.commit()
    with pytest.raises(ValueError, match="already has a payment recorded"):
        pw.reopen_payroll_run(db, run, actor="hr", reason="t")
    db.flush()
    assert item.lateness_manual is True
    assert run.status == "closed"
    assert db.scalar(select(EmployeeDebt.id).where(EmployeeDebt.id == debt.id)) == debt.id
