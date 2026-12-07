"""A backup archive the user deleted keeps its history but stops counting as a restorable copy.

Nothing deletes a backup automatically (Mo, 7 Dec 2026 through Main; Main took automatic deletion out at 2:50 PM the
same day). When he does confirm a cleanup, the run must not keep reading "success" with a path to a file that is gone:
the row moves to "deleted" and its archive path clears, so the page and the restore preview treat it as gone. The
status check constraint gains that one value; nothing else about the row changes.
"""
from alembic import op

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
    # A deleted row cannot go back to 'success' without its archive, so it becomes 'failed' before the old constraint
    # returns: the row still says what happened, and nothing points at a file that is not there.
    op.execute("UPDATE backup_runs SET status = 'failed' WHERE status = 'deleted'")
    op.drop_constraint('ck_backup_runs_status', 'backup_runs', type_='check')
    op.create_check_constraint(
        'ck_backup_runs_status',
        'backup_runs',
        "status IN ('success', 'failed')",
    )
