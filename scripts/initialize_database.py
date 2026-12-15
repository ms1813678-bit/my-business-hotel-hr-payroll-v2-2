"""Apply versioned schema migrations from any working directory."""
import os
from pathlib import Path

from alembic import command
from alembic.config import Config


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    # If this process ever stops making progress, it says where it is by itself: a migration that hangs leaves a stack
    # in the log, so nobody has to wait on a runner to learn that it is stuck (16 Dec 2026).
    import faulthandler

    faulthandler.dump_traceback_later(60, repeat=True)
    try:
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
        try:
            command.upgrade(config, "head")
        except Exception as error:                      # noqa: BLE001 - re-raised below with the blocker named
            if "lock timeout" not in str(error).lower() and "canceling statement" not in str(error).lower():
                raise
            raise ValueError(describe_lock_waiter()) from error
    finally:
        faulthandler.cancel_dump_traceback_later()
    print("Database migrations applied successfully.")


def describe_lock_waiter() -> str:
    """Name what the migration was waiting on: the relation and the pid holding it.

    "canceling statement due to lock timeout" says a lock timed out and nothing else, so the next reader still has to
    guess which table and which session. This reads pg_locks and pg_stat_activity on a connection of its own and puts
    both in the message (16 Dec 2026).
    """
    import psycopg

    url = os.environ.get("DATABASE_URL", "")
    if not url:
        return f"migration blocked by a lock; lock_timeout={os.environ.get('MIGRATION_LOCK_TIMEOUT_MS', '30000')}ms"
    dsn = url.replace("postgresql+psycopg://", "postgresql://", 1)
    try:
        with psycopg.connect(dsn, connect_timeout=10, autocommit=True) as db:
            # The waiting backend is already gone by the time this runs, so what is named is the holder: the backend
            # that still has the exclusive lock, with the relation it holds it on.
            rows = db.execute(
                "SELECT l.relation::regclass::text, l.pid, a.state, left(a.query, 120) "
                "FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
                "WHERE l.granted AND l.relation IS NOT NULL "
                "AND l.mode IN ('AccessExclusiveLock', 'ExclusiveLock') "
                "AND a.datname = current_database() AND a.pid <> pg_backend_pid() LIMIT 3").fetchall()
    except Exception as error:                          # noqa: BLE001 - the message is still useful without the detail
        return (f"migration blocked by a lock; lock_timeout={os.environ.get('MIGRATION_LOCK_TIMEOUT_MS', '30000')}ms "
                f"(holder not readable: {type(error).__name__})")
    if not rows:
        return (f"migration blocked by a lock; lock_timeout={os.environ.get('MIGRATION_LOCK_TIMEOUT_MS', '30000')}ms "
                f"(no exclusive lock holder left to name)")
    named = "; ".join(f"relation {relation} held by pid {pid} ({state})" for relation, pid, state, _query in rows)
    return (f"migration blocked by a lock: {named}; "
            f"lock_timeout={os.environ.get('MIGRATION_LOCK_TIMEOUT_MS', '30000')}ms")


if __name__ == "__main__":
    main()
