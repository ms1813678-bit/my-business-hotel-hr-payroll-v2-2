"""Test-only helper for suites that exercise OLDER migrations' downgrades.

0067 deliberately refuses to downgrade when any of its four tables has rows.
Older-migration tests keep their rows and still need to walk below 0067, so they
discard the UID objects in the disposable test schema first, exactly as the
0067 downgrade would, and move the version row back to 0065. The refusal itself
is proven in tests/test_sync_uid_migration.py; this never runs outside tests.
"""
from sqlalchemy import text

REVISION = '0067_sync_uid_base_entities'
PARENT = '0065_overtime_day_review'
TABLES = ('departments', 'employees', 'leave_types', 'leave_records')


def discard_sync_uid_for_older_downgrade(connection):
    database, schema = connection.execute(text('SELECT current_database(),current_schema()')).one()
    disposable_database = database.startswith(('test_', 'synthetic_', 'checklist', 'guard_', 'uid_')) or database.endswith('_test')
    isolated_schema = schema.startswith(('migration_test_', 'leave_precision_', 'synthetic_ot_migration_'))
    if not (disposable_database or isolated_schema):
        raise RuntimeError('UID test-only discard requires an explicit disposable database or migration schema')
    current = connection.execute(text('SELECT version_num FROM alembic_version')).scalar()
    # Resolve ancestry from this checkout, never hard-code every later head.
    # The migration's own populated-evidence downgrade guards still run.
    from pathlib import Path
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    root=Path(__file__).resolve().parents[1]
    config=Config(str(root/'alembic.ini'))
    config.set_main_option('script_location',str(root/'alembic'))
    scripts=ScriptDirectory.from_config(config)
    descendants={revision.revision for revision in scripts.iterate_revisions('heads',REVISION)}
    if current in descendants:
        # 0084 refuses to downgrade while sync_change_log has rows, and the table is append-only, so tests that
        # share this disposable database leave rows behind. Empty it here (test-only, disposable database checked above).
        if connection.execute(text("SELECT to_regclass('sync_change_log')")).scalar():
            connection.execute(text('ALTER TABLE sync_change_log DISABLE TRIGGER USER'))
            connection.execute(text('DELETE FROM sync_change_log'))
            connection.execute(text('ALTER TABLE sync_change_log ENABLE TRIGGER USER'))
        # 0086 refuses to downgrade while any device state row exists and 0088 refuses while one carries a credential,
        # so a device a file earlier in this disposable database paired stops the walk at 0086 and the caller sees that
        # refusal instead of the one it is testing (measured 10 Dec 2026: 'sync_device_states rows exist', then
        # 'device credentials exist'). The device states are not this test's own, and the migrations below drop the
        # table, so remove them here next to the sync_change_log clear and for the same reason (test-only, disposable
        # database checked above).
        if connection.execute(text("SELECT to_regclass('sync_device_states')")).scalar():
            connection.execute(text('DELETE FROM sync_device_states'))
        from tests.test_leave_precision_migration import migrate
        migrate(connection, REVISION, down=True)
        current = connection.execute(text('SELECT version_num FROM alembic_version')).scalar()
    if current != REVISION:
        return False
    for table in TABLES:
        connection.execute(text(f'DROP TRIGGER trg_{table}_sync_uid_immutable ON {table}'))
        connection.execute(text(f'ALTER TABLE {table} DROP COLUMN sync_uid'))
    connection.execute(text('DROP FUNCTION sync_uid_immutable()'))
    connection.execute(text('DROP FUNCTION sync_uid_new()'))
    connection.execute(text('UPDATE alembic_version SET version_num=:p'), {'p': PARENT})
    return True
