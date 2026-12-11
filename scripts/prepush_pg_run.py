"""Run the PostgreSQL acceptance list against a disposable database, and drop it afterwards.

Why this exists: the ordinary suite runs on SQLite, where `take_exclusive_credential_gate` and the shared gate are both
no-ops, so a route can answer 500 on PostgreSQL while every test that touches it is green. Two pushed heads were caught
that way on 10 and 11 Dec 2026. The list is `scripts/prepush_pg_tests.txt`; the server is `HOTEL_PREPUSH_PG_URL`, and
every run creates its own database from it and drops it again, so no real database is ever touched.

Exit 0 only when every file in the list passes. A list that cannot run at all is a failure, not a pass.
"""
from __future__ import annotations

import fnmatch
import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / "scripts" / "prepush_pg_tests.txt"


def files(changed: list[str] | None = None) -> list[str]:
    """The files to run, with the conditional ones decided by the paths this branch touched.

    A line may carry `when:<glob>[,<glob>...]`: the file runs only when one of the globs matches a changed path. The
    certificate wording lives in a PostgreSQL file that caught a real mismatch on 11 Dec 2026, so it must run when the
    money wording changes - and must not run on a commit that only touches a template, where it costs two minutes and
    proves nothing. Without the changed list the conditional file runs: a gate that cannot see the diff errs towards
    running the test.
    """
    out: list[str] = []
    for line in LIST.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        path, _, condition = line.partition("when:")
        path = path.strip()
        if not condition.strip():
            out.append(path)
            continue
        globs = [glob.strip() for glob in condition.split(",") if glob.strip()]
        if changed is None or any(fnmatch.fnmatch(name, glob) for name in changed for glob in globs):
            out.append(path)
        else:
            print(f"skipped (no money wording in this diff): {path}")
    return out


def main() -> int:
    url = os.environ.get("HOTEL_PREPUSH_PG_URL", "").strip()
    if not url:
        print("HOTEL_PREPUSH_PG_URL is not set")
        return 2
    changed = os.environ.get("PREPUSH_CHANGED_FILES")
    targets = files(changed.splitlines() if changed is not None else None)
    if not targets:
        print(f"{LIST} lists no test file")
        return 2
    base = make_url(url)
    # psycopg takes a plain libpq URL; the SQLAlchemy form (`postgresql+psycopg://`) is for DATABASE_URL only.
    admin_url = base.set(database="postgres").render_as_string(hide_password=False).replace(
        "postgresql+psycopg://", "postgresql://", 1)
    # The name carries "synthetic" on purpose: several *_pg tests skip themselves unless the database name says the
    # run is synthetic, and a skipped test in a green gate is a false green (11 Dec 2026).
    database = "synthetic_prepush_" + uuid.uuid4().hex[:10]
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{database}" ENCODING UTF8 TEMPLATE template0')
    disposable = base.set(database=database).render_as_string(hide_password=False)
    environment = dict(os.environ, DATABASE_URL=disposable, MANUAL_FULLPATH_ACCEPTANCE="1",
                       PYTHONPATH=str(ROOT), APP_ENV="test")
    try:
        migrate = subprocess.run([sys.executable, "-m", "scripts.initialize_database"], cwd=ROOT, env=environment,
                                 capture_output=True, text=True, check=False)
        if migrate.returncode != 0:
            print("the disposable database did not migrate:")
            print(migrate.stdout[-4000:] + migrate.stderr[-4000:])
            return 1
        run = subprocess.run([sys.executable, "-m", "pytest", *targets, "-q"], cwd=ROOT, env=environment,
                             capture_output=True, text=True, check=False)
        if run.returncode != 0:
            print(run.stdout[-8000:] + run.stderr[-4000:])
            return 1
        print(run.stdout.strip().splitlines()[-1] if run.stdout.strip() else "no output")
        return 0
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')


if __name__ == "__main__":
    raise SystemExit(main())
