"""Refuse to serve on a database that is not at the code's migration head (source: none - inherited from ff18ab3b).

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
UNREACHABLE_AR = (
    "البرنامج مش قادر يوصل لقاعدة البيانات.\n"
    "شغّل خدمة PostgreSQL على الجهاز، وبعدها شغّل البرنامج تاني."
)
UNREACHABLE_EN = (
    "The program cannot reach the database.\n"
    "Start the PostgreSQL service on this computer, then start the program again."
)
MISSING_AR = (
    "قاعدة البيانات مش مهيأة للبرنامج.\n"
    "شغّل setup.ps1 من مجلد التثبيت لإنشاء قاعدة البيانات وتطبيق الترقيات، ثم شغّل البرنامج مرة أخرى."
)
MISSING_EN = (
    "The database is not set up for this program.\n"
    "Run setup.ps1 from the installation folder to create the database and apply the migrations, then start again."
)


LOG_DIR = ROOT / "var"   # beside the program; the owner never has to find it, the supporter always can


def applies_to(app_env: str) -> bool:
    """The startup check runs everywhere except an exact test run. Only the value ``test`` (any case) turns it off, so a
    near-miss such as ``Testing`` or ``test-prod`` keeps the check: a back door nobody knows about is worse than a stated
    one (source: none - inherited from 06de03d3)."""
    return (app_env or "").strip().lower() != "test"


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
    # The sentence is for the person in front of the machine: no revision id, no table name, nothing to look up.
    # The two revisions go to the log, where whoever supports the machine can read them (source: none - inherited from 38b46882).
    return UPGRADE_AR + "\n" + UPGRADE_EN


def check(connection) -> dict:
    """The state, with its sentence; raise nothing, so a caller can decide how loudly to say it."""
    state = schema_state(connection)
    state["problem"] = problem_sentence(state)
    return state


def _log_detail(line: str) -> None:
    """The revision ids go to a log file beside the program, never to the screen the owner reads."""
    try:
        folder = LOG_DIR
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "schema-check.log", "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def main() -> int:
    """Command line entry for the Windows launcher: 0 when the database matches, 1 with one sentence when it does not."""
    from app.config import settings

    from sqlalchemy.exc import OperationalError

    engine = create_engine(settings.database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            state = check(connection)
    except OperationalError as exc:
        # The database is not there, or the password is wrong. Saying "upgrade the database" here would send the owner
        # to run migrations against a healthy database while the real fault is a stopped service (source: none - inherited from ac1ef35b).
        _log_detail(f"cannot reach the database: {exc.__class__.__name__}")
        print(UNREACHABLE_AR + "\n" + UNREACHABLE_EN, flush=True)
        return 1
    finally:
        engine.dispose()
    if state["problem"]:
        print(state["problem"], flush=True)
        _log_detail(f"schema check: database {state['current']}, program {state['head']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
