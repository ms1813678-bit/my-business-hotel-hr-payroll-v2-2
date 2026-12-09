"""The program must not start on a database that is not at its own migration head (Main, 9 Dec 2026).

A database left one revision behind answered /login, / and /employees with 200 while /staff-actions failed and
/payroll dropped the connection, so the install looked healthy until the owner reached the broken screen.
"""
from types import SimpleNamespace

import pytest

from app.schema_version import MISSING_AR, UPGRADE_AR, applies_to, check, problem_sentence, schema_state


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


def test_the_sentence_the_owner_reads_never_carries_a_revision_id():
    """Main, 9 Dec 2026: the screen says what to do, not which number is where. The ids belong in the log."""
    state = schema_state(_Connection("0142_leave_ledger_year_key"))
    sentence = problem_sentence(state)
    assert "0142" not in sentence and "0143" not in sentence and "alembic" not in sentence.lower()
    assert "setup.ps1" in sentence


def test_the_launcher_writes_the_two_revisions_to_a_file_not_the_screen(monkeypatch, tmp_path, capsys):
    import app.schema_version as module

    monkeypatch.setattr(module, "LOG_DIR", tmp_path / "var")
    monkeypatch.setattr(module, "current_revision", lambda connection: "0142_leave_ledger_year_key")
    assert module.main() == 1
    printed = capsys.readouterr().out
    assert "0142" not in printed and "0143" not in printed
    log = (tmp_path / "var" / "schema-check.log").read_text(encoding="utf-8")
    assert "0142_leave_ledger_year_key" in log and module.head_revision() in log


def test_only_the_exact_test_environment_turns_the_check_off():
    """A near-miss such as Testing or test-prod must keep the check: the bypass is one value, not a family of them."""
    for on in ("production", "Production", "Testing", "test-prod", "staging", "", "  "):
        assert applies_to(on) is True
    for off in ("test", "TEST", " test "):
        assert applies_to(off) is False


def test_a_device_that_is_not_a_browser_gets_the_sentence_as_json_not_a_500(monkeypatch):
    """The secondary device never sees a Windows screen: its /sync or /employees call must read the sentence, not a
    NameError from the handler (Main, 9 Dec 2026)."""
    import asyncio
    from types import SimpleNamespace

    from app.main import database_schema_handler

    class _Orig(Exception):
        sqlstate = "42703"

    class _Exc(Exception):
        orig = _Orig("column employees.x does not exist")

    request = SimpleNamespace(headers={"accept": "*/*"}, state=SimpleNamespace(language="ar"))
    response = asyncio.run(database_schema_handler(request, _Exc()))
    assert response.status_code == 503
    body = response.body.decode("utf-8")
    assert UPGRADE_AR.splitlines()[0] in body and "42703" not in body


def test_an_unreachable_database_gets_its_own_sentence_not_the_upgrade_one(monkeypatch, capsys, tmp_path):
    """A stopped PostgreSQL or a wrong password is not an un-migrated database: telling the owner to run the installer
    would have them migrate a healthy database while the real fault is a service that is not running."""
    import app.config as config
    import app.schema_version as module

    monkeypatch.setattr(module, "LOG_DIR", tmp_path / "var")
    monkeypatch.setattr(config.settings, "database_url", "postgresql+psycopg://postgres@127.0.0.1:59999/none", raising=False)
    assert module.main() == 1
    printed = capsys.readouterr().out
    assert module.UNREACHABLE_AR.splitlines()[0] in printed
    assert UPGRADE_AR.splitlines()[0] not in printed
    assert "Traceback" not in printed
    assert "cannot reach the database" in (tmp_path / "var" / "schema-check.log").read_text(encoding="utf-8")
