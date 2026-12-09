"""Refuse to serve on a database that is not at the code's migration head (Main, 9 Dec 2026).

The program used to start on any schema: a database left at an older revision answered /login, / and /employees with
200 while /staff-actions failed and /payroll dropped the connection, so it looked like a working install and the owner
found out in the middle of a month. Migrations run in setup.ps1 only, so a newer build started from start.ps1 never
touched the schema.

This module answers one question for the launcher and for the app's own startup: does the database match this code?
When it does not, the launcher prints one sentence in Arabic saying the database needs an upgrade and how to do it,
and the program does not start. Nothing here prints an exception or SQL.
"""
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]

UPGRADE_AR = (
    "قاعدة البيانات محتاجة ترقية قبل تشغيل البرنامج.\n"
    "شغّل setup.ps1 من مجلد التثبيت، أو نفّذ initialize_database، ثم شغّل البرنامج مرة أخرى."
)
UPGRADE_EN = (
    "The database needs an upgrade before the program can start.\n"
    "Run setup.ps1 from the installation folder, or initialize_database, then start the program again."
)
MISSING_AR = (
    "قاعدة البيانات مش مهيأة للبرنامج.\n"
    "شغّل setup.ps1 من مجلد التثبيت لإنشاء قاعدة البيانات وتطبيق الترقيات، ثم شغّل البرنامج مرة أخرى."
)
MISSING_EN = (
    "The database is not set up for this program.\n"
    "Run setup.ps1 from the installation folder to create the database and apply the migrations, then start again."
)


def head_revision() -> str:
    """The migration head this code expects, read from alembic/versions without touching a database."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    heads = list(ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini"))).get_heads())
    if len(heads) != 1:
        raise RuntimeError("The migrations in this build do not have exactly one head.")
    return heads[0]


def current_revision(connection) -> str | None:
    """The revision recorded in the database, or None when the program has never been set up there."""
    try:
        row = connection.execute(text("SELECT version_num FROM alembic_version")).first()
    except Exception:
        return None
    return str(row[0]) if row and row[0] is not None else None


def schema_state(connection) -> dict:
    head = head_revision()
    current = current_revision(connection)
    return {"head": head, "current": current, "matches": current == head, "initialised": current is not None}


def problem_sentence(state: dict) -> str | None:
    """One sentence for the person in front of the machine, or None when the database matches this code."""
    if state["matches"]:
        return None
    if not state["initialised"]:
        return MISSING_AR + "\n" + MISSING_EN
    return UPGRADE_AR + "\n" + UPGRADE_EN + f"\n(database {state['current']}, program {state['head']})"


def check(connection) -> dict:
    """The state, with its sentence; raise nothing, so a caller can decide how loudly to say it."""
    state = schema_state(connection)
    state["problem"] = problem_sentence(state)
    return state


def main() -> int:
    """Command line entry for the Windows launcher: 0 when the database matches, 1 with one sentence when it does not."""
    from app.config import settings

    engine = create_engine(settings.database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            state = check(connection)
    finally:
        engine.dispose()
    if state["problem"]:
        print(state["problem"], flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
