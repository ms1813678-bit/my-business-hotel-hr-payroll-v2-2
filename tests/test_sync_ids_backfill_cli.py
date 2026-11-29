"""Item 6و: the one-time identity backfill CLI (procedure: WRITER DEFAULT, accepted 29 Nov).

First run journals the pre-Q3 identity values, writes the audit row (counts only) and the
one-time marker; a second run refuses; --force re-runs and the service stays idempotent.
Runs against the scratch PostgreSQL database like the race tests: the CLI commits for real,
so fixtures clean up what can be deleted and keep everything tag-unique.
"""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.db import engine, SessionLocal
from app.models import AuditLog, Department, Employee, SyncChangeLog, SystemSetting
from app.sync_backfill import BACKFILL_FIELDS
from app.sync_ids_backfill_cli import MARKER_KEY, _MESSAGES, main

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="postgresql only")

@pytest.fixture()
def seeded():
    t = uuid.uuid4().hex[:8]
    nid = "2980101" + str(int(t, 16) % 10 ** 7).zfill(7)   # national_id is unique: tag-derived
    fid = "FP-" + t
    with SessionLocal() as db:
        db.execute(delete(SystemSetting).where(SystemSetting.key == MARKER_KEY))
        dept = Department(name="cli-" + t, active=True)
        db.add(dept)
        db.flush()
        emp = Employee(code="CLI" + t, full_name="Cli " + t, department_id=dept.id, position="p",
                       hire_date=date(2024, 1, 1), basic_salary=Decimal("1"), daily_hours=Decimal("8"),
                       national_id=nid, fingerprint_id=fid)
        db.add(emp)
        db.commit()
        uid = emp.sync_uid
    yield t, uid, nid, fid
    with SessionLocal() as db:   # audit_logs are immutable (DB trigger): the rows stay, actor is tag-unique
        db.execute(delete(SystemSetting).where(SystemSetting.key == MARKER_KEY))
        db.execute(delete(Employee).where(Employee.code == "CLI" + t))
        db.execute(delete(Department).where(Department.name == "cli-" + t))
        db.commit()


def _journaled(uid):
    with SessionLocal() as db:
        return db.scalars(select(SyncChangeLog).where(
            SyncChangeLog.uid == uid, SyncChangeLog.field.in_(BACKFILL_FIELDS))).all()


def test_first_run_journals_marks_and_audits_counts_only_then_second_run_refuses(seeded):
    t, uid, nid, fid = seeded
    assert main(["--lang", "en", "--actor", "cli-test-" + t]) == 0
    rows = _journaled(uid)
    assert {r.field for r in rows} == set(BACKFILL_FIELDS)
    assert all(r.origin_device_id == "main" for r in rows)
    with SessionLocal() as db:
        marker = db.get(SystemSetting, MARKER_KEY)
        assert marker is not None and marker.updated_by == "cli-test-" + t
        audit = db.scalars(select(AuditLog).where(
            AuditLog.action == "sync_ids_backfill", AuditLog.entity_id == MARKER_KEY,
            AuditLog.actor == "cli-test-" + t)).all()
    assert len(audit) == 1 and "written=2" in audit[0].new_value
    assert nid not in audit[0].new_value and fid not in audit[0].new_value   # counts only, never a value

    assert main(["--lang", "en", "--actor", "cli-test-" + t]) == 1   # the one-time marker refuses a rerun
    assert len(_journaled(uid)) == len(rows)


def test_force_reruns_and_the_service_stays_idempotent(seeded):
    t, uid, _, _ = seeded
    assert main(["--actor", "cli-test-" + t]) == 0
    assert main(["--force", "--actor", "cli-test-" + t]) == 0
    assert len(_journaled(uid)) == 2   # no duplicate journal rows


def test_a_run_with_nothing_to_do_still_records_the_marker(seeded):
    t, uid, _, _ = seeded
    with SessionLocal() as db:
        db.execute(delete(Employee).where(Employee.code == "CLI" + t))
        db.commit()
    assert main(["--actor", "cli-test-" + t]) == 0
    assert _journaled(uid) == []
    with SessionLocal() as db:
        assert db.get(SystemSetting, MARKER_KEY) is not None


def test_cli_messages_are_trilingual_and_pure():
    for key, entry in _MESSAGES.items():
        assert set(entry) == {"ar", "en", "zh"}, key
        for lang in ("en", "zh"):
            assert not any("؀" <= ch <= "ۿ" for ch in entry[lang]), (key, lang)
