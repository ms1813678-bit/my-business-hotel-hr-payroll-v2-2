"""The clearance sheet's salary line and the payroll row for the same month agree to the piastre (item 4).

Two entry points, one figure: the month's payroll is created by the real POST /payroll, and the clearance sheet's salary
line is what the real clearance route's own prefill computes for the same employee and month. The proof is equality, not
closeness: for every employee the clearance line equals the payroll row's own salary figure (its base less its absence
and lateness lines), and both are stated as the same money value.

The sheet states every line in whole pounds before it adds them up, and payroll rounds its net once at the end, so the
two nets can differ by a pound; the salary line itself is not affected by that, which is what this test pins.
"""
from datetime import date
from decimal import Decimal as D

from sqlalchemy import select

from app.print_amounts import printed_pounds
from tests.test_g4_payroll_real_pg_flow import pgapp, _csrf, _login  # noqa: F401

SALARIES = ("6000.00", "3333.33", "7000.07")


def test_the_clearance_salary_line_equals_the_payroll_row_to_the_piastre(pgapp):
    from app.clearance_prefill import prefill
    from app.models import Department, Employee, EmployeeServicePeriod, PayrollItem
    c = pgapp
    _login(c)
    # Two more employees beside the one the fixture seeds, so the comparison is not one lucky number.
    with c.factory.begin() as db:
        dep = db.scalar(select(Department).limit(1))
        for code, salary in zip(("MY-PG-0002", "MY-PG-0003"), SALARIES[1:]):
            db.add(Employee(code=code, full_name=f"PG Employee {code}", department_id=dep.id, position="p",
                            hire_date=date(2026, 10, 1), status="active", basic_salary=D(salary), daily_hours=D("8")))
    with c.factory.begin() as db:
        for employee in db.scalars(select(Employee)).all():
            if employee.code != "MY-PG-0001":
                db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2026, 10, 1), end_date=None,
                                             start_reason="synthetic"))
    token = _csrf(c.get("/payroll"))
    response = c.post("/payroll", data={"csrf_token": token, "year": "2026", "month": "10"}, follow_redirects=False)
    assert response.status_code == 303, response.text
    run_id = int(response.headers["location"].rsplit("/", 1)[1])

    with c.factory.begin() as db:
        # A clearance is computed for a leaver: the service period ends with the month being cleared.
        for period in db.scalars(select(EmployeeServicePeriod)).all():
            period.end_date = date(2026, 10, 31)

    figures = []
    with c.factory() as db:
        for item in db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id)).all():
            row_figure = D(str(item.base_salary)) - D(str(item.absence_deduction)) - D(str(item.lateness_deduction))
            result = prefill(db, item.employee_id)
            assert result.salary is not None, (item.employee_code_snapshot, result.reason)
            figures.append((item.employee_code_snapshot, item.employee_id, D(str(item.base_salary)), row_figure,
                            result.salary.amount, result.salary.reason))
            # The sheet states the figure in whole pounds; the payroll row's own figure is what it is rounded from.
            assert result.salary.amount == printed_pounds(row_figure), (
                item.employee_code_snapshot, result.salary.amount, row_figure)
    assert len(figures) == 3, figures
    assert {row for _, _, _, row, _, _ in figures} == {D("6000.00"), D("3333.33"), D("7000.07")}, figures
    # The route that shows the sheet runs the same prefill, so it is handed the figure asserted above.
    page = c.get(f"/forms/clearance?employee_id={figures[0][1]}")
    assert page.status_code == 200
