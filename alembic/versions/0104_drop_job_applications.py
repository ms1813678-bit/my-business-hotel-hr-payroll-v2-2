"""Drop the job applications table: the application form is print-only (ledger item 11).

Mo's decision (relayed by the lead, 30 Nov 2026 8:01 PM): the data-entry applicant feature is removed and only
the blank printable form stays. Chain/number note: the integrator sets the number and down_revision at assembly
(0103_salary_change_notices is the predecessor). Refuses to drop while any row exists, so no applicant data is deleted
silently. Migration 0095 stays untouched because 0096 chains to it.
"""
from alembic import op
import sqlalchemy as sa

revision = '0104_drop_job_applications'
down_revision = '0103_salary_change_notices'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM job_applications')).scalar_one():
        raise RuntimeError('Refusing to drop job_applications: rows exist. Export or delete them deliberately first.')
    op.drop_index('ix_job_applications_status', table_name='job_applications')
    op.drop_table('job_applications')


def downgrade():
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
