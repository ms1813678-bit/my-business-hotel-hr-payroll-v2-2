"""Migration 0134 on real PostgreSQL, disposable schema, synthetic rows.

The daily overtime award divisor is 8 or 9 (the owner's rule of 5 Dec 2026, through Main). The migration narrows the
constraint from (8, 9, 12) to (8, 9), and refuses to run while a stored award or receipt still carries another value,
because awards are immutable and there is nothing to rewrite.
"""
import json
import uuid
from datetime import date, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app.db import engine as configured_engine

ROOT = Path(__file__).resolve().parents[1]
PREV, REV = "0133_release_reopened", "0134_overtime_divisor_8_9"


@pytest.fixture()
def iso():
    if configured_engine.dialect.name != "postgresql":
        pytest.skip("Migrated PostgreSQL required")
    schema = "otdiv_m_" + uuid.uuid4().hex[:12]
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


def _seed(e, divisor, receipt_divisor=None):
    """One receipt and the award it confirmed. Foreign keys and triggers are off for the insert only: the migration
    reads the two columns, and building the whole payroll chain around them would test nothing about it."""
    stamp = datetime(2026, 11, 30, 12, 0)
    proposal = json.dumps({"item_id": 1, "work_date": "2026-11-30", "manual_hours": "2", "predecessor_id": None,
                           "rate_divisor": receipt_divisor if receipt_divisor is not None else divisor,
                           "reason": "synthetic"})
    with e.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(
            "INSERT INTO overtime_day_review_receipts (id, item_id, work_date, actor_id, session_id, session_version,"
            " proposal_json, source_digest, integrity_digest, created_at, expires_at)"
            " VALUES ('r1', 1, :d, 1, 's', 1, :p, :h, :h, :c, :x)"),
            {"d": date(2026, 11, 30), "p": proposal, "h": "0" * 64, "c": stamp, "x": datetime(2026, 12, 30)})
        c.execute(text(
            "INSERT INTO overtime_day_awards (receipt_id, item_id, work_date, manual_hours, rate_divisor,"
            " source_digest, amount_unrounded, confirmed_by, confirmed_at)"
            " VALUES ('r1', 1, :d, 2, :v, :h, '50', 1, :c)"),
            {"d": date(2026, 11, 30), "v": divisor, "h": "0" * 64, "c": stamp})


def _version(e):
    with e.connect() as c:
        return c.execute(text("SELECT version_num FROM alembic_version")).scalar()


def test_a_stored_award_with_a_twelve_stops_the_migration_and_changes_nothing(iso):
    mig(iso, PREV)
    _seed(iso, 12)
    with pytest.raises(RuntimeError, match="1 stored award"):
        mig(iso, REV)
    assert _version(iso) == PREV


def test_a_receipt_with_a_twelve_stops_the_migration_even_when_the_award_reads_nine(iso):
    mig(iso, PREV)
    _seed(iso, 9, receipt_divisor=12)
    with pytest.raises(RuntimeError, match="1 receipt"):
        mig(iso, REV)
    assert _version(iso) == PREV


def test_a_clean_database_is_narrowed_and_the_database_itself_refuses_a_twelve(iso):
    mig(iso, PREV)
    _seed(iso, 9)
    mig(iso, REV)
    assert _version(iso) == REV
    with pytest.raises(IntegrityError):
        with iso.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(
                "INSERT INTO overtime_day_review_receipts (id, item_id, work_date, actor_id, session_id,"
                " session_version, proposal_json, source_digest, integrity_digest, created_at, expires_at)"
                " VALUES ('r2', 1, '2026-11-29', 1, 's', 1, '{}', 'a', 'a', now(), now() + interval '1 day')"))
            c.execute(text(
                "INSERT INTO overtime_day_awards (receipt_id, item_id, work_date, manual_hours, rate_divisor,"
                " source_digest, amount_unrounded, confirmed_by, confirmed_at)"
                " VALUES ('r2', 1, '2026-11-29', 2, 12, 'a', '50', 1, now())"))


def test_the_downgrade_puts_the_old_constraint_back(iso):
    mig(iso, PREV)
    mig(iso, REV)
    mig(iso, PREV, down=True)
    assert _version(iso) == PREV
    _seed(iso, 12)        # the old constraint accepts it again
