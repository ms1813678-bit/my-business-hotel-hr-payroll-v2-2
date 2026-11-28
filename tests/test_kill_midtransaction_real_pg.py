"""10ت: a process killed in the middle of a payroll close leaves no partial data (real PostgreSQL).

A child process runs the real close_payroll_run, flushes (so the writes exist inside its open
transaction), reports READY, then is killed with SIGKILL before commit. The parent then checks the
committed state is exactly the approved state, and that a normal close afterwards still works once.
Proves: PostgreSQL rolls back an uncommitted close after a hard process kill, and the close is
repeatable. Does not prove: a real power cut, disk loss, pg_restore interruption or Windows behaviour
(SIGKILL is POSIX only, so the test is skipped on Windows). Synthetic data only."""
import os
import signal
import subprocess
import sys
import textwrap
from datetime import date

import pytest
from sqlalchemy import select

from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401
from tests.test_g4_payroll_real_pg_chain import _run, _step

pytestmark = [pytest.mark.usefixtures("after_month_end"),
              pytest.mark.skipif(os.name == "nt", reason="SIGKILL is POSIX only")]

CHILD = textwrap.dedent("""
    import sys, time
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.models import PayrollRun
    from app.payroll_workflow import close_payroll_run
    engine = create_engine(sys.argv[1])
    db = sessionmaker(bind=engine, autoflush=False)()
    run = db.get(PayrollRun, int(sys.argv[2]))
    close_payroll_run(db, run, "killed-child")
    db.flush()
    print("READY", run.status, flush=True)
    time.sleep(300)
""")


def _state(c, run_id):
    from app.models import AdvanceInstallment, AdvanceRequest, PayrollRun
    with c.factory() as db:
        return (db.get(PayrollRun, run_id).status,
                sorted((i.status, i.applied_payroll_run_id) for i in db.scalars(select(AdvanceInstallment))),
                sorted(a.status for a in db.scalars(select(AdvanceRequest))))


def test_sigkill_during_open_close_transaction_rolls_back_everything_and_close_still_works(pgapp):
    c = pgapp; _login(c)
    run_id, tok = _run(c, 2026, 10)
    _step(c, run_id, tok, "approve")
    before = _state(c, run_id)
    assert before[0] == "approved"
    assert before[1] == [("scheduled", None)] and before[2] == ["paid"]
    url = c.factory.kw["bind"].url.render_as_string(hide_password=False)
    p = subprocess.Popen([sys.executable, "-c", CHILD, url, str(run_id)], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, env=dict(os.environ, DATABASE_URL=url))
    try:
        line = p.stdout.readline()
        assert line.startswith("READY"), (line, p.stderr.read() if p.poll() is not None else "")
        assert line.split()[1] == "closed"          # the child really did the writes in its transaction
        p.send_signal(signal.SIGKILL)
        p.wait(timeout=30)
    finally:
        if p.poll() is None:
            p.kill(); p.wait()
    assert p.returncode == -signal.SIGKILL
    assert _state(c, run_id) == before              # nothing committed, nothing partial
    _step(c, run_id, tok, "close")
    after = _state(c, run_id)
    assert after[0] == "closed" and after[1] == [("applied", run_id)] and after[2] == ["deducted"]
