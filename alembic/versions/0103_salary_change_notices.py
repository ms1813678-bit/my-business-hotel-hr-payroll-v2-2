"""Salary change notices (Mo, 30 Nov 2026, option 1): a salary edit by the HR manager or the finance manager applies at once
with effective date and reason, and the other one gets a notice. The table is a synced entity (sync_uid) so a finance device
can send its edit as one record and both devices receive the notices. Seen marks are local to each database and never sync.

Chain note: down_revision is 0100 in this patch; the integrator re-points it to the newest head (0102) when pushing."""
from alembic import op
import sqlalchemy as sa

revision = '0103_salary_change_notices'
down_revision = '0102_payroll_allowances'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('salary_change_notices',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('sync_uid', sa.String(36), nullable=False, server_default=sa.text('sync_uid_new()')),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('old_salary', sa.Numeric(12, 2)),
        sa.Column('new_salary', sa.Numeric(12, 2), nullable=False),
        sa.Column('effective_date', sa.Date(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('actor_role', sa.String(30), nullable=False, server_default='system_admin'),
        sa.Column('actor_label', sa.String(80)),
        sa.Column('status', sa.String(10), nullable=False, server_default='applied'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('hr_seen_at', sa.DateTime(timezone=True)),
        sa.Column('hr_seen_by', sa.String(80)),
        sa.Column('finance_seen_at', sa.DateTime(timezone=True)),
        sa.Column('finance_seen_by', sa.String(80)),
        sa.CheckConstraint('new_salary >= 0', name='ck_salary_change_notices_new_salary'),
        sa.CheckConstraint("actor_role IN ('system_admin','finance')", name='ck_salary_change_notices_actor_role'),
        sa.CheckConstraint("status IN ('pending','applied')", name='ck_salary_change_notices_status'),
        sa.CheckConstraint("length(trim(reason)) > 0", name='ck_salary_change_notices_reason'),
        sa.UniqueConstraint('sync_uid', name='uq_salary_change_notices_sync_uid'))
    from app.sync_uid_mixin import UID_REGEX
    op.create_check_constraint('ck_salary_change_notices_sync_uid_v4', 'salary_change_notices', f"sync_uid ~ '{UID_REGEX}'")
    op.execute("""
        CREATE TRIGGER trg_salary_change_notices_sync_uid_immutable
        BEFORE UPDATE ON salary_change_notices
        FOR EACH ROW WHEN (OLD.sync_uid IS DISTINCT FROM NEW.sync_uid)
        EXECUTE FUNCTION sync_uid_immutable()
    """)
    op.create_index('ix_salary_change_notices_employee', 'salary_change_notices', ['employee_id', 'created_at'])


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT EXISTS (SELECT 1 FROM salary_change_notices)')).scalar():
        raise RuntimeError('Refusing to downgrade: salary change notices exist. Nothing was changed.')
    op.drop_index('ix_salary_change_notices_employee', table_name='salary_change_notices')
    op.execute('DROP TRIGGER trg_salary_change_notices_sync_uid_immutable ON salary_change_notices')
    op.drop_table('salary_change_notices')
