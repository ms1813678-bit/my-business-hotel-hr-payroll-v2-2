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


def test_a_database_holding_no_sick_balance_gets_no_audit_row(engine):
    """A fresh installation has nothing that changed, so it gets no row saying a sick balance was removed.

    0141 writes the audit row only when the database actually held sick ledger rows, because an audit row on an
    installation that never had a sick balance would be a false entry in the log the owner reads (Main, 10 Dec 2026).
    What the file protects is that sick leave no longer carries a balance at all, and that is checked on the column and
    through add_balance_entry above - not through a row this migration deliberately does not write.
    """
    with engine.connect() as conn:
        held = conn.execute(text(
            "SELECT count(*) FROM leave_balance_transactions l JOIN leave_types t ON t.id = l.leave_type_id "
            "WHERE t.code = 'sick'")).scalar()
        rows = conn.execute(text(
            "SELECT count(*) FROM audit_logs WHERE action = 'leave_type_sick_balance_removed'")).scalar()
    if held:
        # An installation that does hold sick ledger rows must say so; the migration writes the row there.
        assert rows >= 1
    else:
        assert rows == 0, "a database with no sick ledger row must not claim a sick balance was removed"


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
