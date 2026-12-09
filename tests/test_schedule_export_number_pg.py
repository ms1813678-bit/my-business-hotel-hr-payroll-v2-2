"""One export number, one week (SCH-1), on real PostgreSQL in a disposable schema.

The weekly export number used to be `max(export_id) + 1` read with no lock, so two exports opened at the same moment
took the same number; the returned file then resolved through an unordered `.first()`, which is how a valid returned
week came to be refused as another week's. The number now comes from a counter row taken with SELECT ... FOR UPDATE, and
schedule_weeks.export_id is unique (migration 0135).

Each test builds the whole schema from the migrations, so the constraint and the counter are the ones a real database
gets, not something the test wrote itself.
"""
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import sessionmaker

from app.db import engine as configured_engine

ROOT = Path(__file__).resolve().parents[1]
PREV, REV = "0134_overtime_divisor_8_9", "0135_schedule_export_number"
HEAD = "0136_schedule_export_issues"
SATURDAY = date(2026, 12, 5)


@pytest.fixture()
def iso():
    if configured_engine.dialect.name != "postgresql":
        pytest.skip("Migrated PostgreSQL required")
    schema = "schexp_" + uuid.uuid4().hex[:12]
    with configured_engine.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    e = create_engine(configured_engine.url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield e
    finally:
        e.dispose()
        with configured_engine.begin() as c:
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def mig(e, rev, down=False):
    cfg = Config(str(ROOT / "alembic.ini"))
    with e.begin() as c:
        cfg.attributes["connection"] = c
        (command.downgrade if down else command.upgrade)(cfg, rev)


def _week(e, export_id, week_start=SATURDAY, department_id=1):
    """One register row. Foreign keys are off for this insert only: the migration reads the export number, and building
    a department around it would test nothing about it."""
    with e.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO schedule_weeks (department_id, week_start, status, export_id, created_by)"
                       " VALUES (:d, :w, 'draft', :x, 'synthetic')"),
                  {"d": department_id, "w": week_start, "x": export_id})


def _constraint_count(c):
    """The unique constraint on this schema's register, not on any other schema of the same database."""
    return c.execute(text(
        "SELECT count(*) FROM pg_constraint k JOIN pg_class t ON t.oid = k.conrelid"
        " JOIN pg_namespace n ON n.oid = t.relnamespace"
        " WHERE k.conname = 'uq_schedule_weeks_export_id' AND n.nspname = current_schema()")).scalar()


def test_upgrade_creates_the_counter_table_and_makes_the_number_unique(iso):
    """What this used to pin and what it pins now.

    It used to pin that the migration itself seeded the counter row from the register's maximum, so a fresh database
    carried `(1, 7)` before any export ran. Main's decision (9 Dec 2026) is that a fresh database holds no data row, so
    the migration now only creates the table and the constraint, and the row appears at the first export, seeded from
    the register as it stands then - which the next test proves.
    """
    mig(iso, PREV)
    _week(iso, 5)
    _week(iso, 7, week_start=date(2026, 12, 12))
    mig(iso, REV)
    with iso.begin() as c:
        assert c.execute(text("SELECT count(*) FROM schedule_export_counters")).scalar() == 0
    # The database itself now refuses a second week carrying a number a week already has.
    with pytest.raises(IntegrityError):
        _week(iso, 7, week_start=date(2026, 12, 19))


def test_the_first_export_creates_the_counter_seeded_from_the_register(iso):
    """No migration row, so the first export creates it: 7 already handed out means the next number is 8."""
    from app.schedule_routes import _reserve_export_id
    mig(iso, PREV)
    _week(iso, 5)
    _week(iso, 7, week_start=date(2026, 12, 12))
    mig(iso, REV)
    with iso.begin() as c:
        assert c.execute(text("SELECT count(*) FROM schedule_export_counters")).scalar() == 0
    Session = sessionmaker(bind=iso)
    with Session() as db:
        assert _reserve_export_id(db) == 8
        db.commit()
    with iso.begin() as c:
        assert c.execute(text("SELECT id, last_export_id FROM schedule_export_counters")).fetchall() == [(1, 8)]


def test_upgrade_refuses_a_register_that_already_shares_a_number(iso):
    mig(iso, PREV)
    _week(iso, 9)
    _week(iso, 9, week_start=date(2026, 12, 12))
    with pytest.raises(RuntimeError) as refused:
        mig(iso, REV)
    assert "9 on 2 weeks" in str(refused.value)
    with iso.begin() as c:
        assert _constraint_count(c) == 0, "nothing was changed on a register it refused"


def test_the_number_is_handed_out_under_a_lock(iso):
    """The second export waits for the first to commit instead of taking the same number.

    With the old `max(export_id) + 1` this test fails at the `pytest.raises`: the second session returns at once and
    takes the number the first session is still holding.
    """
    from app.schedule_routes import _reserve_export_id

    mig(iso, REV)
    sm = sessionmaker(bind=iso, autoflush=False, autocommit=False)
    first = sm()
    first_number = _reserve_export_id(first)

    second = sm()
    second.execute(text("SET lock_timeout = '400ms'"))
    with pytest.raises(OperationalError):
        _reserve_export_id(second)
    second.rollback()

    first.commit()
    third = sm()
    next_number = _reserve_export_id(third)
    third.commit()
    assert next_number == first_number + 1


def test_downgrade_removes_the_counter_and_the_constraint(iso):
    mig(iso, REV)
    mig(iso, PREV, down=True)
    with iso.begin() as c:
        assert c.execute(text("SELECT to_regclass('schedule_export_counters')")).scalar() is None
        assert _constraint_count(c) == 0


def test_a_number_that_names_two_weeks_is_refused_not_picked(iso):
    """Before the unique constraint the unordered `.first()` chose the week, so a valid returned file was refused as
    another week's. The register cannot hold two rows on one number any more; if it ever does, the resolve refuses
    instead of guessing."""
    from app.schedule_return import ScheduleReturnRefused, _resolve_week

    mig(iso, HEAD)  # the resolve reads the export-issue table 0136 adds, so this needs the real head
    with iso.begin() as c:
        c.execute(text("ALTER TABLE schedule_weeks DROP CONSTRAINT uq_schedule_weeks_export_id"))
    _week(iso, 11)
    _week(iso, 11, week_start=date(2026, 12, 12))
    manifest = SimpleNamespace(export_id=11, department_id=1, week_start=SATURDAY)
    db = sessionmaker(bind=iso)()
    try:
        with pytest.raises(ScheduleReturnRefused) as refused:
            _resolve_week(db, manifest)
        assert getattr(refused.value, "code", str(refused.value)) == "foreign_workbook"
    finally:
        db.close()
