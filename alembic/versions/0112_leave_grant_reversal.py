"""Audited reversal of a posted carry/zero election: append-only reversal table, receipt sequence.

Original receipts are never changed or deleted. A re-carry or re-zero after a reversal is a new
receipt with the next sequence number. One ACTIVE receipt per employee/type/year is enforced in code.
"""
from alembic import op
import sqlalchemy as sa

revision = '0112_leave_grant_reversal'
down_revision = '0111_ai_message_origin'
branch_labels = None
depends_on = None


def upgrade():
    # ADD COLUMN with a constant default fires no UPDATE trigger and rewrites no receipt content.
    for table in ('leave_carry_allocations', 'leave_zero_decisions'):
        op.add_column(table, sa.Column('sequence', sa.Integer(), nullable=False, server_default='1'))
    op.drop_constraint('uq_leave_carry_source_year', 'leave_carry_allocations', type_='unique')
    op.create_unique_constraint('uq_leave_carry_source_year_seq', 'leave_carry_allocations',
                                ['employee_id', 'leave_type_id', 'source_year', 'sequence'])
    op.drop_constraint('uq_leave_zero_source_year', 'leave_zero_decisions', type_='unique')
    op.create_unique_constraint('uq_leave_zero_source_year_seq', 'leave_zero_decisions',
                                ['employee_id', 'leave_type_id', 'source_year', 'sequence'])
    op.create_table('leave_consumption_reversals',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('kind', sa.String(16), nullable=False),
        sa.Column('receipt_id', sa.String(64), nullable=False),
        sa.Column('employee_id', sa.Integer(), sa.ForeignKey('employees.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('leave_type_id', sa.Integer(), sa.ForeignKey('leave_types.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('source_year', sa.Integer(), nullable=False),
        sa.Column('amount_canonical', sa.Text(), nullable=False),
        sa.Column('reversal_ledger_id', sa.Integer(), sa.ForeignKey('leave_balance_transactions.id', ondelete='RESTRICT'), unique=True),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('request_json', sa.Text(), nullable=False),
        sa.Column('request_digest', sa.String(64), nullable=False),
        sa.Column('result_json', sa.Text(), nullable=False),
        sa.Column('result_digest', sa.String(64), nullable=False),
        sa.Column('actor', sa.String(255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('kind', 'receipt_id', name='uq_leave_reversal_receipt'),
        sa.CheckConstraint("kind IN ('carry','zero')", name='ck_leave_reversal_kind'))
    op.execute("""CREATE FUNCTION prevent_leave_reversal_mutation() RETURNS trigger AS $$
    BEGIN RAISE EXCEPTION 'leave grant reversal receipt is immutable'; END; $$ LANGUAGE plpgsql""")
    for command in ('UPDATE', 'DELETE', 'TRUNCATE'):
        op.execute(f'CREATE TRIGGER trg_leave_reversal_{command.lower()} BEFORE {command} ON leave_consumption_reversals '
                   'FOR EACH STATEMENT EXECUTE FUNCTION prevent_leave_reversal_mutation()')


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text('SELECT count(*) FROM leave_consumption_reversals')).scalar_one():
        raise RuntimeError('Refusing downgrade: grant reversal evidence exists.')
    for table in ('leave_carry_allocations', 'leave_zero_decisions'):
        if bind.execute(sa.text(f'SELECT count(*) FROM {table} WHERE sequence <> 1')).scalar_one():
            raise RuntimeError('Refusing downgrade: re-issued receipts exist.')
    op.drop_table('leave_consumption_reversals')
    op.execute('DROP FUNCTION prevent_leave_reversal_mutation()')
    op.drop_constraint('uq_leave_zero_source_year_seq', 'leave_zero_decisions', type_='unique')
    op.create_unique_constraint('uq_leave_zero_source_year', 'leave_zero_decisions', ['employee_id', 'leave_type_id', 'source_year'])
    op.drop_constraint('uq_leave_carry_source_year_seq', 'leave_carry_allocations', type_='unique')
    op.create_unique_constraint('uq_leave_carry_source_year', 'leave_carry_allocations', ['employee_id', 'leave_type_id', 'source_year'])
    for table in ('leave_zero_decisions', 'leave_carry_allocations'):
        op.drop_column(table, 'sequence')
