"""Sync incomplete employees (stage 4c, writer default). Depends on 0088_sync_device_credentials. Adds one table.

One row per employee created on a device and not yet completed by the administrator on main (SYNC_DESIGN rule 8: the new
employee stays pending/incomplete and the administrator is alerted; the table itself is a writer default)."""
from alembic import op
import sqlalchemy as sa

revision = '0089_sync_incomplete_employees'
down_revision = '0088_sync_device_credentials'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('sync_incomplete_employees',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('employee_uid', sa.String(36), nullable=False),
        sa.Column('device_id', sa.String(64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_by', sa.String(80), nullable=True),
        sa.UniqueConstraint('employee_uid', name='uq_sync_incomplete_employees_uid'),
        sa.CheckConstraint('(completed_at IS NULL) = (completed_by IS NULL)', name='ck_sync_incomplete_employees_done'))
    op.create_index('ix_sync_incomplete_employees_open', 'sync_incomplete_employees', ['completed_at'])


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM sync_incomplete_employees')).scalar_one():
        raise RuntimeError('Refusing downgrade: incomplete-employee records exist.')
    op.drop_index('ix_sync_incomplete_employees_open', table_name='sync_incomplete_employees')
    op.drop_table('sync_incomplete_employees')
