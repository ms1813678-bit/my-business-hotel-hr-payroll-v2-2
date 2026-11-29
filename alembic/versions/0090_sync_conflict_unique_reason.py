"""Sync conflicts: allow the unique_collision reason (6و sync review finding).

Depends on 0089_sync_incomplete_employees; the writer re-chains the number at assembly (0097 is a
working number - 0090 is taken). A device value that collides with a UNIQUE field of ANOTHER record
(national_id, fingerprint_id, code) becomes a recorded conflict with this reason instead of rolling
the whole session back; see app/sync_executor.py."""
import sqlalchemy as sa
from alembic import op

revision = '0090_sync_conflict_unique_reason'
down_revision = '0089_sync_incomplete_employees'
branch_labels = None
depends_on = None

_WITH_COLLISION = ("reason IN ('same_field_changed', 'delete_against_edit', 'edit_on_deleted',"
                   " 'create_on_deleted', 'unique_collision')")
_WITHOUT_COLLISION = ("reason IN ('same_field_changed', 'delete_against_edit', 'edit_on_deleted',"
                      " 'create_on_deleted')")


def upgrade():
    op.drop_constraint('ck_sync_conflicts_reason', 'sync_conflicts', type_='check')
    op.create_check_constraint('ck_sync_conflicts_reason', 'sync_conflicts', _WITH_COLLISION)


def downgrade():
    # same-style refusal as the other sync migrations: never delete conflict evidence to
    # satisfy the re-added 4-reason CHECK (reviewer 2, 29 Nov 2026)
    if op.get_bind().execute(sa.text(
            "SELECT count(*) FROM sync_conflicts WHERE reason = 'unique_collision'")).scalar_one():
        raise RuntimeError('Refusing downgrade: unique_collision conflict rows exist.')
    op.drop_constraint('ck_sync_conflicts_reason', 'sync_conflicts', type_='check')
    op.create_check_constraint('ck_sync_conflicts_reason', 'sync_conflicts', _WITHOUT_COLLISION)
