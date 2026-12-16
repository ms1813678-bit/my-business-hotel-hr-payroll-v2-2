"""A backup archive the user deleted keeps its history but stops counting as a restorable copy.

Nothing deletes a backup automatically (Mo, 7 Dec 2026; Instinct took automatic deletion out at 2:50 PM the
same day). When he does confirm a cleanup, the run must not keep reading "success" with a path to a file that is gone:
the row moves to "deleted" and its archive path clears, so the page and the restore preview treat it as gone. The
status check constraint gains that one value; nothing else about the row changes.
"""
from alembic import op
import sqlalchemy as sa

revision = '0126_backup_deleted_status'
down_revision = '0125_item_overtime_divisor'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint('ck_backup_runs_status', 'backup_runs', type_='check')
    op.create_check_constraint(
        'ck_backup_runs_status',
        'backup_runs',
        "status IN ('success', 'failed', 'deleted')",
    )


def downgrade():
    # The previous schema has two values, success and failed, and neither is true of a backup the user deleted. The step
    # back used to write 'failed' over it, so the history said the copy failed when someone had deleted it on purpose
    # (review, 16 Dec 2026). It refuses instead while any row carries the value it cannot express.
    deleted = op.get_bind().execute(sa.text("SELECT count(*) FROM backup_runs WHERE status = 'deleted'")).scalar_one()
    if deleted:
        raise RuntimeError(
            f"Refusing downgrade 0126_backup_deleted_status: {deleted} backup row(s) are marked deleted, and the "
            "previous schema has no value that says so. Restore the backup taken before this migration if you really "
            "need the earlier schema."
        )
    op.drop_constraint('ck_backup_runs_status', 'backup_runs', type_='check')
    op.create_check_constraint(
        'ck_backup_runs_status',
        'backup_runs',
        "status IN ('success', 'failed')",
    )
