"""The figures the reviewer saw are recorded, so approval compares against the screen and not against a guess.

Decision 11 refuses an approval that would change figures the reviewer looked at. Taking that snapshot at approval time
was wrong twice over: taken after the entry linking it already carried the late reward (reviewer3 M4 on 438ce82), and
taken before the linking it counted the linking's own recompute as a change and refused approvals that should pass (CI
run 47952364360 on 7d59c54). This table stores the figures whenever a recompute saves them for the reviewer, which is
the only honest record of what was on the screen.
"""
from alembic import op
import sqlalchemy as sa

revision = '0128_review_figures'
down_revision = '0127_absence_days_manual'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'payroll_review_figures',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('payroll_run_id', sa.Integer(), sa.ForeignKey('payroll_runs.id', ondelete='CASCADE'), nullable=False),
        sa.Column('item_id', sa.Integer(), sa.ForeignKey('payroll_items.id', ondelete='CASCADE'), nullable=False),
        sa.Column('figures', sa.Text(), nullable=False),
        sa.Column('seen_entries', sa.Text(), nullable=False, server_default='[]'),
        sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('payroll_run_id', 'item_id', name='uq_payroll_review_figures_item'),
    )
    op.create_index('ix_payroll_review_figures_payroll_run_id', 'payroll_review_figures', ['payroll_run_id'])
    op.create_index('ix_payroll_review_figures_item_id', 'payroll_review_figures', ['item_id'])


def downgrade():
    op.drop_index('ix_payroll_review_figures_item_id', table_name='payroll_review_figures')
    op.drop_index('ix_payroll_review_figures_payroll_run_id', table_name='payroll_review_figures')
    op.drop_table('payroll_review_figures')
