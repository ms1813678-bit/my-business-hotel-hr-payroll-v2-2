"""Job applications (Personal History Form), ledger item 11 (writer design).

One new table. No existing table or row is touched. Personal data: HR (system_admin) only, enforced in the routes.
Chain note: down_revision must be re-chained by the integrator to the head that exists at assembly time (0094 here).
"""
from alembic import op
import sqlalchemy as sa

revision = '0095_job_applications'
down_revision = '0094_leave_policy_effective_year'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'job_applications',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('first_name', sa.String(200), nullable=False),
        sa.Column('father_name', sa.String(200), nullable=False),
        sa.Column('mobile', sa.String(200), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='new'),
        sa.Column('data', sa.JSON(), nullable=False),
        sa.Column('created_by', sa.String(80), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_by', sa.String(80)),
        sa.Column('updated_at', sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('new', 'reviewing', 'accepted', 'rejected')", name='ck_job_applications_status'),
        sa.CheckConstraint('length(trim(first_name)) > 0 AND length(trim(father_name)) > 0 AND length(trim(mobile)) > 0',
                           name='ck_job_applications_required'),
    )
    op.create_index('ix_job_applications_status', 'job_applications', ['status'])


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM job_applications')).scalar_one():
        raise RuntimeError('Refusing downgrade: job applications exist.')
    op.drop_index('ix_job_applications_status', table_name='job_applications')
    op.drop_table('job_applications')
