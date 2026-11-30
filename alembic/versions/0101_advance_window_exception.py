"""Advance request-window exception (item 4, letter j). Depends on 0100_insurance_entries. Adds four columns and one check to advance_requests.

Mo (28 Nov 2026 20:11:44, read in meaning, relayed by Main): advance requests stay allowed only on days 15-22 of the month, and an
exception to that window exists. The mandatory written reason mirrors the cap-exception decision (29 Nov 2026 00:44:47); the roles that
may grant it are an OPEN QUESTION to Mo (sent 30 Nov 2026 16:58), parameterised in app.advance_workflow.WINDOW_EXCEPTION_ROLES."""
from alembic import op
import sqlalchemy as sa

revision = '0101_advance_window_exception'
down_revision = '0100_insurance_entries'
branch_labels = None
depends_on = None

CHECK = ("window_exception = false OR (window_exception_reason IS NOT NULL AND length(trim(window_exception_reason)) >= 3 "
         "AND window_exception_by IS NOT NULL AND window_exception_at IS NOT NULL)")


def upgrade():
    op.add_column('advance_requests', sa.Column('window_exception', sa.Boolean(), nullable=False, server_default=sa.text('false')))
    op.add_column('advance_requests', sa.Column('window_exception_reason', sa.Text(), nullable=True))
    op.add_column('advance_requests', sa.Column('window_exception_by', sa.String(80), nullable=True))
    op.add_column('advance_requests', sa.Column('window_exception_at', sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint('ck_advance_requests_window_exception', 'advance_requests', CHECK)


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM advance_requests WHERE window_exception')).scalar_one():
        raise RuntimeError('Refusing downgrade: advance window exceptions are recorded.')
    op.drop_constraint('ck_advance_requests_window_exception', 'advance_requests', type_='check')
    for column in ('window_exception_at', 'window_exception_by', 'window_exception_reason', 'window_exception'):
        op.drop_column('advance_requests', column)
