"""The two annual-entitlement facts on the employee file: the disability category and hazardous work.

Main's queue item 3 (8 Dec 2026). Both default to false, so every employee without them keeps exactly the tier the
existing rules give. A separate migration because a migration already applied is never edited.
"""
from alembic import op

revision = '0131_employee_leave_flags'
down_revision = '0130_previous_service'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS disability_category BOOLEAN NOT NULL DEFAULT false")
    op.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS hazardous_work BOOLEAN NOT NULL DEFAULT false")


def downgrade():
    op.execute("ALTER TABLE employees DROP COLUMN IF EXISTS hazardous_work")
    op.execute("ALTER TABLE employees DROP COLUMN IF EXISTS disability_category")
