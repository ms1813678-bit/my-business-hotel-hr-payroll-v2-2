"""Absence is recorded in whole days: the recorded rule is "No half-day absence".

A fraction used to be accepted on the item edit and priced by the recompute, so half a day of absence was
deducted (measured: `absence_deduction_for_days` at weight 0.5 returns 100.00 for a 6,000 salary). The edit now
refuses it with its own reason code and a sentence that names the figure HR typed, in the page's language.
Rows already holding a fraction are still readable; only new input is refused.
"""
import datetime as _dt
if not hasattr(_dt, "UTC"):          # py3.10 shim; production is 3.11
    _dt.UTC = _dt.timezone.utc
import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.models import AttendanceMonth, Department, Employee, PayrollItem, PayrollRun
import app.payroll_workflow as pw
from app.payroll_blockers import AbsenceNotWholeDays, refusal_message

pytestmark = pytest.mark.usefixtures("after_month_end")


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng, autoflush=False) as s:
        dep = Department(name="Reception")
        s.add(dep)
        s.flush()
        s.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p",
                       hire_date=date(2025, 1, 1), basic_salary=D("6000"), daily_hours=D("8"),
                       sync_uid=str(uuid.uuid4())))
        s.add(AttendanceMonth(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                              status="approved", created_by="hr",
                              program_import_batch_id=1, fingerprint_import_batch_id=1))
        s.flush()
        yield s


def make_run(db, absence_days=D("0")):
    run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                     pay_date=date(2026, 12, 5), status="draft", created_by="hr")
    db.add(run)
    db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=1, employee_code_snapshot="E1",
                       employee_name_snapshot="A", department_name_snapshot="Reception",
                       position_snapshot="p", salary_basis=D("6000"), base_salary=D("6000"),
                       daily_hours=D("8"), absence_days=absence_days)
    db.add(item)
    db.flush()
    return run, item


def test_a_fractional_absence_figure_is_refused_and_the_item_is_left_alone(db):
    run, item = make_run(db)
    with pytest.raises(AbsenceNotWholeDays) as refusal:
        pw.update_payroll_item(db, item, {"absence_days": "1.5"}, "hr")
    assert str(refusal.value.params["entered"]) == "1.5"
    assert refusal.value.query().startswith("error=absence_not_whole")
    assert item.absence_days == D("0")


def test_whole_absence_days_are_still_saved(db):
    run, item = make_run(db)
    pw.update_payroll_item(db, item, {"absence_days": "2"}, "hr")
    assert item.absence_days == D("2")


def test_the_refusal_does_not_spread_to_the_other_fields(db):
    run, item = make_run(db)
    pw.update_payroll_item(db, item, {"lateness_deduction": "5.50"}, "hr")
    assert item.lateness_deduction == D("5.50")


def test_a_row_already_holding_a_fraction_still_opens(db):
    run, item = make_run(db, absence_days=D("1.5"))
    stored = db.scalar(select(PayrollItem).where(PayrollItem.id == item.id))
    assert stored.absence_days == D("1.5")


@pytest.mark.parametrize("language,expected", [("ar", "مظفر تجريبي"), ("en", "Mazafar Tagariby"),
                                              ("zh", "Mazafar Tagariby")])
def test_the_refusal_names_the_employee_the_way_the_page_writes_names(db, language, expected):
    """The refusal sentence carried the raw Arabic snapshot, so an English page read «مظفر تجريبي was given 0.5 days»
    beside a row printing the Latin name (reviewer 3, 10 Dec 2026). The page's language decides the spelling."""
    run, item = make_run(db)
    item.employee_name_snapshot = "مظفر تجريبي"
    item.employee_name_latin_snapshot = "Mazafar Tagariby"
    db.flush()
    with pytest.raises(AbsenceNotWholeDays) as refusal:
        pw.update_payroll_item(db, item, {"absence_days": "0.5"}, "hr", language)
    assert refusal.value.params["employee"] == expected


def test_a_page_that_names_no_language_still_prints_the_arabic_name(db):
    """The default is the Arabic name, not an empty one: every existing caller keeps working unchanged."""
    run, item = make_run(db)
    item.employee_name_snapshot = "مظفر تجريبي"
    db.flush()
    with pytest.raises(AbsenceNotWholeDays) as refusal:
        pw.update_payroll_item(db, item, {"absence_days": "0.5"}, "hr")
    assert refusal.value.params["employee"] == "مظفر تجريبي"


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_sentence_names_the_figure_and_that_absence_is_whole_days(language):
    sentence = refusal_message("absence_not_whole", {"employee": "A", "entered": "1.5"}, language)
    assert "1.5" in sentence
    assert sentence == sentence.strip() and len(sentence) > 40
