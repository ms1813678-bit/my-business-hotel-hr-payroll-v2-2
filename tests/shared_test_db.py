"""A test database that more than one thread can use.

An in-memory SQLite database on StaticPool is a single DBAPI connection shared by every session - including the threads
the application starts at boot. A rollback in one of those sessions rolls back the connection another session is still
writing on, so a fixture that commits and then reads the id of what it just wrote finds the row gone: measured on 15 Dec
2026 as `ObjectDeletedError: Instance '<Employee ...>' has been deleted, or its row is otherwise not present` in the
forms fixtures, once in about eight runs of the same file.

A file-backed database gives each session its own connection, which is what the real install has. It also keeps the rows
when the last connection is closed, so a fixture cannot lose its data between two requests.
"""
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


def file_backed_engine(directory, name: str = "test.db") -> Engine:
    """One SQLite file per test, with a connection per session."""
    path = Path(directory) / name
    return create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
