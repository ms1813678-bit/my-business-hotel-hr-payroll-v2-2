"""A leave confirmed in a new year asks for the year close, and says so in the confirmer's own terms.

The year-transition module refuses the money paths with "Reviewed year-transition checkpoint required before
next-year earning". That sentence reached `confirm_leave` unchanged, so an employee confirming a January leave was told
about a checkpoint and next-year earnings instead of the step in front of them (review, 11 Dec 2026). The condition is
untouched; only the sentence the confirmer reads, in the three languages.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.ai_error_display import known_reason
from app.db import SessionLocal
from app.models import Department, Employee, LeaveRecord, LeaveType

SENTENCE = ('قبل تأكيد إجازة في سنة جديدة، لازم إقفال مُراجَع للسنة السابقة. راجع إقفال السنة من شاشة الإجازات '
            'وبعدين أكّد الطلب.')


@pytest.fixture()
def draft_leave():
    with SessionLocal() as db:
        transaction = db.connection().begin_nested()
        department = Department(name="Synthetic confirm sentence", active=True)
        db.add(department)
        db.flush()
        employee = Employee(code="SYN-CONFIRM", full_name="Synthetic only", department_id=department.id,
                            position="Synthetic", hire_date=date(2025, 1, 1), status="active",
                            basic_salary=Decimal(1), daily_hours=Decimal(8))
        db.add(employee)
        db.flush()
        leave_type = LeaveType(code="SYN-ANNUAL", name_ar="سنوية تجريبية", name_en="Synthetic annual",
                               active=True, tracks_balance=True)
        db.add(leave_type)
        db.flush()
        record = LeaveRecord(employee_id=employee.id, leave_type_id=leave_type.id, start_date=date(2027, 1, 4),
                             end_date=date(2027, 1, 5), calendar_days=2, charged_days=Decimal(2),
                             reason="Synthetic", status="draft", created_by="synthetic")
        db.add(record)
        db.flush()
        yield db, record
        transaction.rollback()
        db.rollback()


def test_confirming_a_new_year_leave_asks_for_the_year_close_in_words_the_confirmer_knows(draft_leave, monkeypatch):
    import app.leave_year_transition as year_transition
    from app.leave_workflow import confirm_leave

    db, record = draft_leave

    def refuse(*_args, **_kwargs):
        raise ValueError("Reviewed year-transition checkpoint required before next-year earning.")

    monkeypatch.setattr(year_transition, "require_transition_before_money", refuse)
    with pytest.raises(ValueError) as refusal:
        confirm_leave(db, record, "synthetic-actor", identity={})
    assert str(refusal.value) == SENTENCE
    assert "checkpoint" not in str(refusal.value) and "next-year" not in str(refusal.value)


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_sentence_is_answered_in_the_page_language(language):
    sentence = known_reason(ValueError(SENTENCE), language)
    assert sentence and "checkpoint" not in sentence
    if language == "ar":
        assert sentence == SENTENCE
    else:
        assert "year" in sentence.lower() or "年度" in sentence
