"""Advance cap exception (item 4, letter z). Depends on 0089_sync_incomplete_employees. Adds five columns and one check to advance_requests.

Mo (29 Nov 2026, 12:42:42 AM): an exception option above the 25% cap exists for the HR manager and the finance manager only; the reason is
mandatory. Upper limit: 50% of the cap basis,
Mo, 29 Nov 2026 1:57:32 AM, text "جوبتك 50%" (exact spelling), a native reply to the assistant's 1:27:49 AM mockup message that said the 50% was provisional (Mo wrote only the 50%; "of basic, twice the 25% cap" is the assistant's reading, as the cap is on basic per Mo 12:41:54 AM). The rest (one advance only, no second approver, the part above the cap kept for reports) are WRITER DEFAULTS, questions still open for Mo."""
from alembic import op
import sqlalchemy as sa

revision = '0091_advance_cap_exception'
down_revision = '0090_sync_conflict_unique_reason'
branch_labels = None
depends_on = None

CHECK = ("cap_exception = false OR (cap_exception_reason IS NOT NULL AND length(trim(cap_exception_reason)) >= 3 "
         "AND cap_exception_by IS NOT NULL AND cap_exception_at IS NOT NULL AND cap_exception_over IS NOT NULL "
         "AND cap_exception_over > 0 AND advance_type = 'regular')")


def upgrade():
    op.add_column('advance_requests', sa.Column('cap_exception', sa.Boolean(), nullable=False, server_default=sa.text('false')))
    op.add_column('advance_requests', sa.Column('cap_exception_reason', sa.Text(), nullable=True))
    op.add_column('advance_requests', sa.Column('cap_exception_by', sa.String(80), nullable=True))
    op.add_column('advance_requests', sa.Column('cap_exception_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('advance_requests', sa.Column('cap_exception_over', sa.Numeric(12, 2), nullable=True))
    op.create_check_constraint('ck_advance_requests_cap_exception', 'advance_requests', CHECK)


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM advance_requests WHERE cap_exception')).scalar_one():
        raise RuntimeError('Refusing downgrade: advance cap exceptions are recorded.')
    op.drop_constraint('ck_advance_requests_cap_exception', 'advance_requests', type_='check')
    for column in ('cap_exception_over', 'cap_exception_at', 'cap_exception_by', 'cap_exception_reason', 'cap_exception'):
        op.drop_column('advance_requests', column)
