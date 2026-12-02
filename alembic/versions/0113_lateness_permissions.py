"""Lateness permissions P15 and P120 assigned by HR (one event each, once per month, rules in code)."""
from alembic import op
import sqlalchemy as sa

revision = '0113_lateness_permissions'
down_revision = '0112_leave_grant_reversal'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('lateness_permissions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('month_start', sa.Date(), nullable=False),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('code', sa.String(10), nullable=False),
        sa.Column('assigned_by', sa.String(80), nullable=False),
        sa.Column('assigned_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('reason', sa.Text()),
        sa.UniqueConstraint('employee_id', 'work_date', 'kind', name='uq_lateness_permission_day_kind'),
        sa.UniqueConstraint('employee_id', 'work_date', name='uq_lateness_permission_one_per_day'),
        sa.UniqueConstraint('employee_id', 'month_start', 'code', name='uq_lateness_permission_month_code'),
        sa.CheckConstraint("kind IN ('late', 'early')", name='ck_lateness_permission_kind'),
        sa.CheckConstraint("code IN ('P15', 'P120')", name='ck_lateness_permission_code'),
        sa.CheckConstraint("code <> 'P15' OR kind = 'late'", name='ck_lateness_permission_p15_arrival'))
    op.create_index('ix_lateness_permissions_employee_id', 'lateness_permissions', ['employee_id'])
    op.create_index('ix_lateness_permissions_work_date', 'lateness_permissions', ['work_date'])


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM lateness_permissions')).scalar_one():
        raise RuntimeError('Refusing downgrade: lateness permissions exist.')
    op.drop_table('lateness_permissions')
