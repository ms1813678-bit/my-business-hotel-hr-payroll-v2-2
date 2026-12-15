from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool

from app import models  # noqa: F401
from app.config import settings
from app.db import Base

import os

# Bounded on the connection alembic itself uses, not on some other connection in the runner: a migration waiting on a
# lock waits forever by default, and a Linux session sat inside one while the job's log said nothing (16 Dec 2026).
LOCK_TIMEOUT_MS = int(os.environ.get("MIGRATION_LOCK_TIMEOUT_MS", "30000"))
STATEMENT_TIMEOUT_MS = int(os.environ.get("MIGRATION_STATEMENT_TIMEOUT_MS", "300000"))
MIGRATION_CONNECT_ARGS = {
    "options": f"-c lock_timeout={LOCK_TIMEOUT_MS} -c statement_timeout={STATEMENT_TIMEOUT_MS}",
}

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name, disable_existing_loggers=False)
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_with_connection(connection):
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    supplied_connection = config.attributes.get("connection")
    if supplied_connection is not None:
        _run_with_connection(supplied_connection)
        return

    # A migration that waits on a lock waits forever by default: one Linux job showed a session's migration quiet for
    # minutes while the whole suite waited on it (job 152943899327, 16 Dec 2026). The lock wait and the statement are
    # bounded here, on the connection that runs them, so a blocked migration fails with the table and the holder named
    # instead of hanging. The values are generous enough for every migration this project has.
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=MIGRATION_CONNECT_ARGS,
    )
    with connectable.connect() as connection:
        _run_with_connection(connection)


run_migrations_offline() if context.is_offline_mode() else run_migrations_online()
