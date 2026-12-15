"""In-process migrations preserve existing application logger availability."""
import logging
from pathlib import Path
from uuid import uuid4
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from app.db import engine
from app import ai_local_config as cfg


def test_inprocess_migration_does_not_disable_existing_application_warning():
    schema='logging_'+uuid4().hex[:12]
    previous=cfg._log.disabled
    try:
        cfg._log.disabled=False
        with engine.begin() as db:
            db.execute(text(f'CREATE SCHEMA "{schema}"'))
            db.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            config=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'))
            config.attributes['connection']=db
            command.upgrade(config,'head')
            assert cfg._log.disabled is False
            # Capture after migration, whose fileConfig can change root handlers.
            from unittest import TestCase
            with TestCase().assertLogs(cfg._log,level=logging.WARNING) as output:
                assert cfg.resolve_model({'LOCAL_AI_MODEL':'unsafe model'},'/nonexistent/.env')==cfg.DEFAULT_MODEL
            assert output.records and all('unsafe model' not in item.getMessage() for item in output.records)
    finally:
        cfg._log.disabled=previous
        with engine.begin() as db:db.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))


# The expected migration head lives in tests/migration_head.py, and these three checks are what make a new migration
# fail once, here, instead of leaving five stale literals behind (8 Dec 2026: adding 0128_review_figures left
# five migration tests asserting 0127).
def test_the_expected_migration_head_is_the_single_head():
    from tests.migration_head import HEAD, heads

    assert heads() == [HEAD]


def test_every_migration_file_is_in_the_chain():
    from tests.migration_head import chain, declared_revisions

    missing = declared_revisions() - set(chain())
    assert missing == set(), f"migration files not reachable from the head: {sorted(missing)}"


def test_every_down_revision_points_at_a_real_migration():
    from tests.migration_head import chain, script_directory

    scripts = script_directory()
    known = set(chain())
    broken = {}
    for revision in chain():
        parents = scripts.get_revision(revision).down_revision
        if parents is None:
            continue
        for parent in (parents if isinstance(parents, tuple) else (parents,)):
            if parent not in known:
                broken[revision] = parent
    assert broken == {}, f"down_revision pointing at a migration that is not in the chain: {broken}"


def _postgres_server() -> str:
    """The PostgreSQL server this run talks to, read from the environment, never a fixed port.

    The probe created its database on 127.0.0.1:55432 - this laptop's port. The Linux job exposes PostgreSQL on 5432,
    so the check failed with `connection refused` on a head whose single revision was correct: the assertion before it
    passed (16 Dec 2026). The address comes from DATABASE_URL, or from PGPORT when only that is set.
    """
    import os
    from urllib.parse import urlsplit

    raw = os.environ.get("DATABASE_URL", "")
    if raw:
        parts = urlsplit(raw.replace("postgresql+psycopg", "postgresql", 1))
        user = parts.username or "postgres"
        auth = f"{user}:{parts.password}" if parts.password else user
        host = parts.hostname or "127.0.0.1"
        port = parts.port or int(os.environ.get("PGPORT") or 5432)
        return f"postgresql://{auth}@{host}:{port}/"
    return f"postgresql://postgres@127.0.0.1:{os.environ.get('PGPORT') or 55432}/"


def test_one_head_from_an_empty_database_to_head():
    """`alembic upgrade head` on an empty database must land on exactly one head, and alembic_version must say so.

    A second, dangling head would make the upgrade ambiguous on a fresh install - the one path a hotel laptop takes
    (parent's call, 16 Dec 2026).
    """
    import os
    import subprocess
    import sys

    import psycopg

    from tests.migration_head import HEAD, heads

    assert heads() == [HEAD], heads()
    base = _postgres_server()
    name = 'migration_head_probe'
    with psycopg.connect(base + 'postgres', autocommit=True) as db:
        db.execute(f'DROP DATABASE IF EXISTS {name}')
        db.execute(f'CREATE DATABASE {name}')
    try:
        env = dict(os.environ, DATABASE_URL=(base + name).replace('postgresql://', 'postgresql+psycopg://'))
        ran = subprocess.run([sys.executable, '-m', 'scripts.initialize_database'], env=env,
                             capture_output=True, text=True)
        assert ran.returncode == 0, ran.stderr[-600:]
        with psycopg.connect(base + name) as db:
            versions = [row[0] for row in db.execute('SELECT version_num FROM alembic_version').fetchall()]
        assert versions == [HEAD], versions
    finally:
        with psycopg.connect(base + 'postgres', autocommit=True) as db:
            db.execute(f'DROP DATABASE IF EXISTS {name}')
