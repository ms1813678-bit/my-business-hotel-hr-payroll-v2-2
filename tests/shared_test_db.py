"""A test database that more than one thread can use.

An in-memory SQLite database on StaticPool is a single DBAPI connection shared by every session - including the threads
the application starts at boot. A rollback in one of those sessions rolls back the connection another session is still
writing on, so a fixture that commits and then reads the id of what it just wrote finds the row gone: measured on 15 Dec
2026 as `ObjectDeletedError: Instance '<Employee ...>' has been deleted, or its row is otherwise not present` in the
forms fixtures, once in about eight runs of the same file.

A file-backed database gives each session its own connection, which is what the real install has. It also keeps the rows
when the last connection is closed, so a fixture cannot lose its data between two requests.
"""
import os
import uuid
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine

# A file per test costs a file on disk for every test that uses the app. On a machine with a memory-backed /dev/shm the
# file goes there instead: measured on test_routes_security.py, a file in the temporary directory took 52 s against 30 s
# for the shared in-memory connection, and the whole point of the file is a connection per session, not the disk.
_MEMORY_DIR = Path("/dev/shm")

# Nothing deletes these files while the tests run - measured on 15 Dec 2026: 664 of them left in /dev/shm after a few
# runs - and /dev/shm is memory, so a session on a small runner can fill it. The session fixture in tests/conftest.py
# empties this set when the session ends.
_CREATED = set()


def remove_created_files() -> int:
    """Delete the test database files this process made, and say how many went."""
    removed = 0
    for path in list(_CREATED):
        try:
            path.unlink()
            removed += 1
        except FileNotFoundError:
            pass
        except OSError:
            continue
        _CREATED.discard(path)
    return removed


def file_backed_engine(directory, name: str = "test.db") -> Engine:
    """One SQLite file per test, with a connection per session."""
    base = _MEMORY_DIR if _MEMORY_DIR.is_dir() and os.access(_MEMORY_DIR, os.W_OK) else Path(directory)
    path = base / f"{uuid.uuid4().hex}-{name}"
    # A five second busy timeout: a lock held by another connection raises OperationalError with its name instead
    # of waiting, which is what a session killed at the 1500 s cap looked like on Windows (15 Dec 2026).
    _CREATED.add(path)
    engine = create_engine(f"sqlite:///{path}",
                           connect_args={"check_same_thread": False, "timeout": 5})

    @event.listens_for(engine, "connect")
    def _no_fsync(dbapi_connection, _record):
        # A test database is thrown away when the test ends, so the journal and the fsync buy nothing: measured on
        # test_routes_security.py, these three cut the cost the file added back to what the in-memory connection took.
        cursor = dbapi_connection.cursor()
        for statement in ("PRAGMA journal_mode=MEMORY", "PRAGMA synchronous=OFF", "PRAGMA temp_store=MEMORY"):
            cursor.execute(statement)
        cursor.close()

    return engine
