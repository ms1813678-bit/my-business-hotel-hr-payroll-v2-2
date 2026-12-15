"""Session guard: the suite only runs against a fully migrated database.

The application relies on objects that ``Base.metadata.create_all`` never
creates (for example the audit-log immutability trigger from migration 0009).
Running the suite against a ``create_all``-built database can therefore pass
while the real install would behave differently. Require the configured
PostgreSQL database to sit at the alembic head before any test runs.

Prepare a test database with ``python -m scripts.initialize_database`` (or
``alembic upgrade head``) and point ``DATABASE_URL`` at it. See
docs/TESTING.md.
"""

import os
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import text

from tests import utf8_read_guard
from tests.shared_test_db import remove_created_files

PROJECT_ROOT = Path(__file__).resolve().parents[1]
utf8_read_guard.install()


def _alembic_head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    return ScriptDirectory.from_config(config).get_current_head()


@pytest.fixture(autouse=True, scope="session")
def require_migrated_database():
    from app.db import engine

    if engine.dialect.name != "postgresql":
        return
    expected = _alembic_head()
    with engine.connect() as connection:
        try:
            current = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        except Exception:
            current = None
    if current != expected:
        pytest.fail(
            "The test database is not migrated to the alembic head "
            f"(found: {current or 'no alembic_version table'}, expected: {expected}). "
            "Tests that run on a create_all-built database miss real-install "
            "behavior such as the audit-log immutability trigger. Initialize it "
            "with `python -m scripts.initialize_database` or `alembic upgrade head` "
            "before running the suite. See docs/TESTING.md.",
            pytrace=False,
        )
    # A matching version stamp is not proof of a real migration: a
    # create_all-built database can be stamped with the head revision while
    # missing everything the migrations create beyond tables. Verify the
    # actual objects the suite depends on.
    with engine.connect() as connection:
        triggers = {
            row[0]
            for row in connection.execute(text(
                "SELECT tgname FROM pg_trigger "
                "WHERE tgrelid = to_regclass('audit_logs') AND tgenabled = 'O'"
            ))
        }
    required = (
        {"trg_audit_logs_immutable"}
        if engine.dialect.name == "postgresql"
        else {"trg_audit_logs_no_update", "trg_audit_logs_no_delete"}
    )
    missing = required - triggers
    if missing:
        pytest.fail(
            "The test database is stamped at the alembic head but is missing "
            f"enabled database objects the real migration chain creates: {sorted(missing)}. "
            "It was likely built with create_all and stamped manually, or a "
            "required trigger was disabled, so tests would miss real-install "
            "behavior. Rebuild it with "
            "`python -m scripts.initialize_database` or `alembic upgrade head`. "
            "See docs/TESTING.md.",
            pytrace=False,
        )
    if engine.dialect.name == "postgresql":
        # sync_uid objects (0067): enabled immutability triggers and named constraints.
        uid_tables = ("departments", "employees", "leave_types", "leave_records")
        with engine.connect() as connection:
            uid_triggers = {r[0] for r in connection.execute(text(
                "SELECT g.tgname FROM pg_trigger g JOIN pg_class c ON c.oid=g.tgrelid WHERE c.relnamespace=current_schema()::regnamespace AND g.tgenabled = 'O' AND NOT g.tgisinternal "
                "AND tgname LIKE 'trg\\_%\\_sync\\_uid\\_immutable'"))}
            uid_constraints = {r[0] for r in connection.execute(text(
                "SELECT conname FROM pg_constraint WHERE connamespace = current_schema()::regnamespace "
                "AND conname LIKE '%\\_sync\\_uid%'"))}
        uid_required = {f"trg_{t}_sync_uid_immutable" for t in uid_tables}
        uid_required_constraints = {f"{k}_{t}_sync_uid{'_v4' if k == 'ck' else ''}"
                                    for t in uid_tables for k in ("uq", "ck")}
        uid_missing = (uid_required - uid_triggers) | (uid_required_constraints - uid_constraints)
        if uid_missing:
            pytest.fail(
                "The test database lacks enabled sync_uid objects the migration chain "
                f"creates: {sorted(uid_missing)}. Rebuild with `alembic upgrade head`. "
                "Behavioural enforcement is proven in tests/test_sync_uid_migration.py.",
                pytrace=False,
            )
    if engine.dialect.name == "postgresql":
        from tests.sync_uid_guard import verify_sync_uid_enforcement
        verify_sync_uid_enforcement(engine)

    if engine.dialect.name == "postgresql":
        # An enabled-looking trigger name is still not proof: probe the actual
        # behavior with a rolled-back INSERT+UPDATE so a same-named but
        # ineffective trigger cannot make the suite look protected. The
        # transaction always rolls back, so the probe leaves no data behind.
        probe_error = None
        connection = engine.connect()
        transaction = connection.begin()
        try:
            probe_id = connection.execute(text(
                "INSERT INTO audit_logs (actor, action, entity_type, entity_id, created_at) "
                "VALUES ('suite_guard_probe', 'guard_probe', 'suite', '0', now()) RETURNING id"
            )).scalar()
            connection.execute(
                text("UPDATE audit_logs SET actor = actor WHERE id = :id"), {"id": probe_id}
            )
        except Exception as exc:  # noqa: BLE001 - the trigger's exception type is driver-specific
            probe_error = exc
        finally:
            # Roll back explicitly even when the probe failed: engine.begin()
            # would commit the probe INSERT if the UPDATE wrongly succeeded,
            # and pytest.fail inside the with block would abort the commit but
            # the explicit rollback is the guarantee that no probe row remains.
            try:
                transaction.rollback()
            finally:
                connection.close()
        if probe_error is None:
            pytest.fail(
                "The audit log immutability trigger exists but did not block an "
                "UPDATE probe, so tests would not verify real-install protection. "
                "Rebuild the test database with `python -m scripts.initialize_database` "
                "or `alembic upgrade head`. See docs/TESTING.md.",
                pytrace=False,
            )
        if "immutable" not in str(probe_error):
            raise probe_error


@pytest.fixture
def after_month_end(monkeypatch):
    """Pin the payroll approval clock far after any synthetic test month (the month-end approval rule)."""
    import datetime as _dt
    import app.payroll_workflow as _pw
    monkeypatch.setattr(_pw, "_approval_today", lambda: _dt.date(2099, 1, 10))


def _live_fastapi_apps():
    """Every FastAPI object a test module can register routes on: the current app.main.app and the module-level `app` (or
    `application`) of every loaded module. test_routes_security reloads app.main, so older app objects stay alive in the
    test modules that imported them at collection time."""
    import sys

    from fastapi import FastAPI

    found = {}
    for module in list(sys.modules.values()):
        namespace = getattr(module, "__dict__", None)
        if not namespace:
            continue
        for name in ("app", "application"):
            candidate = namespace.get(name)
            if isinstance(candidate, FastAPI):
                found[id(candidate)] = candidate
    return list(found.values())


@pytest.fixture(autouse=True)
def _restore_app_lifespan_context():
    """include_router replaces app.router.lifespan_context on every call, and tests only trim app.router.routes, so
    wrapper layers pile up over a long single-process run until startup hits the recursion limit. Put it back, on every
    app object (not only the current app.main.app: after a reload of app.main the sync tests still register on the old one)."""
    import app.main  # noqa: F401  (make sure the application module is loaded, as before)

    saved = [(application, application.router.lifespan_context) for application in _live_fastapi_apps()]
    try:
        yield
    finally:
        for application, context in saved:
            application.router.lifespan_context = context


@pytest.fixture(autouse=True)
def _department_files_supplied_to_the_real_gate(request, monkeypatch):
    """Month and payroll approval require a returned department file for every staffed department (0011).

    The check itself is never disabled: it runs on every approval in the suite, with its real queries.
    When a test's own fixtures did not supply the files, the rows the import workflow writes are
    supplied here and the check is asked again, so the test gets what the rule needs instead of being
    exempted from it. Tests that assert the block itself mark `department_file_rule` and see the
    untouched check.
    """
    if request.node.get_closest_marker("department_file_rule"):
        return
    import app.department_file_requirement as rule
    real = rule.require_department_files

    def supplying(db, period_start, period_end):
        try:
            real(db, period_start, period_end)
        except rule.MissingDepartmentFilesError:
            for name in rule.missing_department_files(db, period_start, period_end):
                seed_department_file(db, period_start, name)
            real(db, period_start, period_end)

    monkeypatch.setattr(rule, "require_department_files", supplying)


def pytest_configure(config):
    config.addinivalue_line("markers", "department_file_rule: run the real department-file approval block")


def _department_file_actor_id(db):
    """The account the seeded rows are attributed to: any existing one, or a fresh test account.

    The export and preparation rows carry a real foreign key to admin_accounts, and a test that
    never created an account would otherwise make the seed itself fail.
    """
    from uuid import uuid4

    from sqlalchemy import select

    from app.models import AdminAccount

    actor_id = db.scalar(select(AdminAccount.id).order_by(AdminAccount.id).limit(1))
    if actor_id is not None:
        return actor_id
    account = AdminAccount(username=f"test-seed-{uuid4().hex[:12]}", password_hash="x",
                           display_name="Department file seed", role="system_admin")
    db.add(account)
    db.flush()
    return account.id


def seed_department_file(db, period_start, department_name, *, invalidated=False, imported=True):
    """Give a test the returned department file that month approval and payroll approval require (0011).

    The real gate runs in every test now, so a test that approves a month or a payroll run must supply
    the file for every staffed department. This writes the same rows the import workflow writes: an
    export manifest naming the department and the month start, its preparation receipt, and the
    'department_file_imported' audit row the requirement reads.
    """
    import json
    from datetime import datetime, timezone
    from app.models import AuditLog, DepartmentWorkbookExport, DepartmentWorkbookPreparation

    suffix = f"{period_start.isoformat()}-{department_name}"
    actor_id = _department_file_actor_id(db)
    manifest = {"version": 1, "manifest": {"department": department_name,
                                           "month_start": period_start.isoformat()}}
    export = DepartmentWorkbookExport(
        id=f"test-seed-{suffix}", actor_id=actor_id, manifest_json=json.dumps(manifest),
        manifest_sha256="0" * 64, source_digest="0" * 64, created_at=datetime.now(timezone.utc),
        invalidated_at=datetime.now(timezone.utc) if invalidated else None)
    db.add(export)
    db.flush()
    preparation = DepartmentWorkbookPreparation(
        export_id=export.id, return_sha256=f"{suffix:0<64}"[:64], actor_id=actor_id, evidence_json="{}",
        created_at=datetime.now(timezone.utc))
    db.add(preparation)
    db.flush()
    if imported:
        db.add(AuditLog(actor="test", action="department_file_imported",
                        entity_type="department_workbook_preparation", entity_id=str(preparation.id),
                        reason="test fixture: the returned file this month"))
        db.flush()
    return preparation


def seed_department_files_for_month(db, period_start, period_end):
    """Seed the file for every department that had staff in the month (what the gate asks for)."""
    from app.department_file_requirement import departments_with_staff
    for name in sorted(departments_with_staff(db, period_start, period_end)):
        seed_department_file(db, period_start, name)

# A session killed at the 1500 s cap used to say only which session it was, because pytest's output was collected in
# memory and thrown away with the kill (15 Dec 2026). With CI_TEST_PROGRESS=1 every test prints the line it starts on,
# flushed, so the log names the test that was running; with TEST_HANG_SECONDS set a thread names a test that passes
# that many seconds and ends the process, because the harness has no per-test timeout and Windows has no SIGALRM.
_PROGRESS = os.environ.get("CI_TEST_PROGRESS") == "1"
_HANG_SECONDS = float(os.environ.get("TEST_HANG_SECONDS") or 0)
_CURRENT = {"nodeid": "", "started": 0.0}
# pytest captures fd 1 and 2 for the duration of a test, so a line printed from inside one is swallowed when the
# process is ended abruptly. The runner therefore hands over a file of its own, and the workflow prints that file.
_PROGRESS_FILE = os.environ.get("CI_TEST_PROGRESS_FILE") or ""


def _log(line):
    if _PROGRESS_FILE:
        try:
            with open(_PROGRESS_FILE, "a", encoding="utf-8", errors="replace") as handle:
                handle.write(line + "\n")
            return
        except OSError:
            pass
    print(line, flush=True)


def pytest_runtest_logstart(nodeid, location):
    if not _PROGRESS:
        return
    _CURRENT["nodeid"] = nodeid
    _CURRENT["started"] = time.monotonic()
    _log(f"START {nodeid} {time.strftime('%H:%M:%S')}")


def pytest_runtest_logfinish(nodeid, location):
    _CURRENT["nodeid"] = ""


# An Event, never time.sleep: tests patch time.sleep to record or skip the login delay, and a patched sleep turned this
# loop into a spin that held the GIL and starved the very test it was watching. The Windows shard then read
# "HANG ... after 300s" and died at the watchdog's own exit code 97 (15 Dec 2026).
_STALL_WATCH_TICK = threading.Event()


def _watch_for_a_stalled_test():
    while True:
        _STALL_WATCH_TICK.wait(5)
        started = _CURRENT["started"]
        if _HANG_SECONDS and started and time.monotonic() - started > _HANG_SECONDS:
            _log(f"HANG {_CURRENT['nodeid']} after {time.monotonic() - started:.0f}s")
            os._exit(97)


if _HANG_SECONDS:
    threading.Thread(target=_watch_for_a_stalled_test, daemon=True).start()


@pytest.fixture(scope="session", autouse=True)
def _remove_the_test_database_files():
    """A test database file is never deleted while the tests run, and /dev/shm is memory."""
    yield
    remove_created_files()
