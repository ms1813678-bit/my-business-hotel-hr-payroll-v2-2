"""refuse a negative basic salary at the table, not only in the form

Revision ID: 0147_employee_basic_nonnegative
Revises: 0146_sync_conflict_snapshot
"""
from alembic import op

revision = '0147_employee_basic_nonnegative'
down_revision = '0146_sync_conflict_snapshot'
branch_labels = None
depends_on = None


def upgrade():
    # NOT VALID: the rule holds for every write from now on, and a database that already carries a bad row still
    # migrates instead of failing on deploy. Validating it is a separate, deliberate step (MOD-1).
    op.execute("ALTER TABLE employees ADD CONSTRAINT ck_employee_basic CHECK (basic_salary >= 0) NOT VALID")


def downgrade():
    op.execute("ALTER TABLE employees DROP CONSTRAINT IF EXISTS ck_employee_basic")
