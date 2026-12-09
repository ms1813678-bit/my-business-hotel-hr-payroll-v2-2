"""Every export number a week was issued stays resolvable (SCH-3 a), on real PostgreSQL in a disposable schema.

Re-exporting the same department and week overwrote `schedule_weeks.export_id`, so a workbook printed before the
re-export named a number nothing carried any more and the valid returned file was refused as `foreign_workbook`.
Migration 0136 adds `schedule_export_issues`: one row per number issued for a week, which is what a returned file
resolves through now. The register column stays as the last number issued, for display.

Each test builds the whole schema from the migrations, so the table and the seed are what a real database gets.
"""
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.db import engine as configured_engine
from app.schedule_return import ScheduleReturnRefused, _number_names_week, _resolve_week

ROOT = Path(__file__).resolve().parents[1]
PREV, REV = "0135_schedule_export_number", "0136_schedule_export_issues"
SATURDAY = date(2026, 12, 5)


@pytest.fixture()
def iso():
    if configured_engine.dialect.name != "postgresql":
        pytest.skip("Migrated PostgreSQL required")
    schema = "schexpi_" + uuid.uuid4().hex[:12]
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
    with e.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        row = c.execute(text("INSERT INTO schedule_weeks (department_id, week_start, status, export_id, created_by)"
                             " VALUES (:d, :w, 'draft', :x, 'synthetic') RETURNING id"),
                        {"d": department_id, "w": week_start, "x": export_id}).scalar()
    return row


def _manifest(export_id, week_start=SATURDAY, department_id=1):
    return SimpleNamespace(export_id=export_id, department_id=department_id, week_start=week_start)


def _session(e):
    return sessionmaker(bind=e)()


def test_upgrade_seeds_one_issue_per_register_number(iso):
    mig(iso, PREV)
    week = _week(iso, 5)
    mig(iso, REV)
    with iso.connect() as c:
        rows = c.execute(text("SELECT week_id, export_id FROM schedule_export_issues")).fetchall()
    assert rows == [(week, 5)]


def test_a_file_printed_before_a_reexport_still_names_its_week(iso):
    mig(iso, REV)
    week = _week(iso, 5)
    with iso.begin() as c:  # the seed put 5 in the issues table; a re-export takes 6 and records both
        c.execute(text("INSERT INTO schedule_export_issues (week_id, export_id) VALUES (:w, 5), (:w, 6)"), {"w": week})
        c.execute(text("UPDATE schedule_weeks SET export_id = 6 WHERE id = :w"), {"w": week})
    db = _session(iso)
    try:
        assert _resolve_week(db, _manifest(5))["id"] == week, "the earlier file must still resolve to its week"
        assert _resolve_week(db, _manifest(6))["id"] == week, "and so must the newer one"
        assert _number_names_week(db, week, 5) is True
        assert _number_names_week(db, week, 6) is True
    finally:
        db.close()


def test_a_number_issued_for_another_week_names_only_that_week(iso):
    mig(iso, REV)
    mine = _week(iso, 5)
    other = _week(iso, 9, week_start=date(2026, 12, 12))
    db = _session(iso)
    try:
        with pytest.raises(ScheduleReturnRefused) as refused:
            _resolve_week(db, _manifest(9))
        assert getattr(refused.value, "code", str(refused.value)) == "wrong_week", \
            "it resolves to the week it was issued for, not to mine"
        assert _number_names_week(db, mine, 9) is False
        assert _number_names_week(db, other, 9) is True
    finally:
        db.close()


def test_downgrade_drops_the_issues(iso):
    mig(iso, REV)
    mig(iso, PREV, down=True)
    with iso.connect() as c:
        exists = c.execute(text("SELECT to_regclass('schedule_export_issues')")).scalar()
    assert exists is None
