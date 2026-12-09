"""Sick leave is counted on its rolling window, not on a balance (Main, 9 Dec 2026).

Two counters for the same days disagreed on screen, and the split rule follows `tracks_balance`, so a sick request
across the year boundary would have been split over two earning years. The seed in 0016 could not fix an existing
installation, so 0141 flips the type and names any sick ledger rows it left untouched.
"""
import os

import pytest
from sqlalchemy import create_engine, text


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("needs the migrated database")
    return create_engine(url)


def test_sick_leave_does_not_track_a_balance(engine):
    with engine.connect() as conn:
        rows = dict(conn.execute(text("SELECT code, tracks_balance FROM leave_types")).all())
    assert rows.get("sick") is False
    assert rows.get("annual") is True, "annual leave keeps its balance"
    assert rows.get("casual") is True, "casual leave keeps its balance"


def test_the_change_is_named_in_the_audit_log(engine):
    with engine.connect() as conn:
        found = conn.execute(text(
            "SELECT reason FROM audit_logs WHERE action = 'leave_type_sick_balance_removed' ORDER BY id DESC LIMIT 1"
        )).scalar()
    assert found and "rolling window" in found


def test_a_balance_entry_for_sick_is_refused_rather_than_written(engine):
    from sqlalchemy.orm import Session
    from app.leave_workflow import add_balance_entry
    from app.models import LeaveType
    from decimal import Decimal as D

    with Session(engine) as session:
        sick = session.query(LeaveType).filter_by(code="sick").one()
        with pytest.raises(ValueError, match="does not use a balance"):
            add_balance_entry(session, employee_id=1, leave_type=sick, transaction_type="leave_use",
                              days_delta=D("-1"), reason="sick day", actor="hr")
