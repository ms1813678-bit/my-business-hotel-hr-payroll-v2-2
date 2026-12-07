"""An absence-days figure HR typed on the payroll item is pinned, like the lateness deduction already is.

Absence days are computed from the day register and its day weights when the run is created, and the recompute now
reads the current weights so a weight raised on a draft month reaches the salary (reviewer3 M5 on 438ce82). But the
run screen also lets HR type the figure, and without a marker the next refresh would replace that typed figure
silently. This column says HR typed it, so the rules leave it alone; every other item follows the weights.
"""
from alembic import op
import sqlalchemy as sa

revision = '0127_absence_days_manual'
down_revision = '0126_backup_deleted_status'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'payroll_items',
        sa.Column('absence_days_manual', sa.Boolean(), nullable=False, server_default='false'),
    )


def downgrade():
    op.drop_column('payroll_items', 'absence_days_manual')
