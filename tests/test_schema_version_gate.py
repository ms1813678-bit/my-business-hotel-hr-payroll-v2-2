"""The program must not start on a database that is not at its own migration head (Main, 9 Dec 2026).

A database left one revision behind answered /login, / and /employees with 200 while /staff-actions failed and
/payroll dropped the connection, so the install looked healthy until the owner reached the broken screen.
"""
from types import SimpleNamespace

import pytest

from app.schema_version import MISSING_AR, UPGRADE_AR, check, problem_sentence, schema_state


class _Connection:
    """A connection whose only answer is the revision the database records."""

    def __init__(self, revision):
        self.revision = revision

    def execute(self, _statement):
        if self.revision is None:
            raise RuntimeError("no alembic_version table")
        return SimpleNamespace(first=lambda: (self.revision,))


def test_a_database_at_the_head_has_no_problem():
    state = schema_state(_Connection(__import__("app.schema_version", fromlist=["head_revision"]).head_revision()))
    assert state["matches"] is True and state["initialised"] is True
    assert problem_sentence(state) is None


def test_a_database_one_revision_behind_refuses_with_the_upgrade_sentence():
    state = schema_state(_Connection("0142_leave_ledger_year_key"))
    sentence = problem_sentence(state)
    assert state["matches"] is False
    assert UPGRADE_AR.splitlines()[0] in sentence
    assert "setup.ps1" in sentence


def test_a_database_that_was_never_set_up_says_so():
    sentence = problem_sentence(schema_state(_Connection(None)))
    assert MISSING_AR.splitlines()[0] in sentence


def test_the_launcher_check_exits_non_zero_on_a_mismatch(monkeypatch, capsys):
    import app.schema_version as module

    monkeypatch.setattr(module, "current_revision", lambda connection: "0142_leave_ledger_year_key")
    assert module.main() == 1
    printed = capsys.readouterr().out
    assert UPGRADE_AR.splitlines()[0] in printed


def test_the_launcher_check_exits_zero_on_a_matching_database(monkeypatch):
    import app.schema_version as module

    monkeypatch.setattr(module, "current_revision", lambda connection: module.head_revision())
    assert module.main() == 0


def test_the_real_database_in_this_run_is_at_the_head():
    from sqlalchemy import create_engine

    from app.config import settings
    from app.schema_version import check as real_check

    if not settings.database_url.startswith("postgresql"):
        pytest.skip("the schema check only applies to PostgreSQL")
    engine = create_engine(settings.database_url)
    try:
        with engine.connect() as connection:
            state = real_check(connection)
    finally:
        engine.dispose()
    assert state["matches"] is True, state
