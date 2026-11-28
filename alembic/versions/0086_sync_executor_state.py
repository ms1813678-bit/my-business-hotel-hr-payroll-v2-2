"""Sync executor state: device states, conflict list, returned sessions (item 6, part 1).

Adds three new tables only. No business table, column or row changes.
Downgrade refuses while any row exists: these tables are decision/audit
records, dropping them would erase administrator decisions silently.
"""
from alembic import op
import sqlalchemy as sa

revision = '0086_sync_executor_state'
down_revision = '0085_late_entry_months'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('sync_device_states',
        sa.Column('device_id', sa.String(64), primary_key=True),
        sa.Column('role', sa.String(20), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='active'),
        sa.Column('paired_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_by', sa.String(80), nullable=True),
        sa.Column('last_counter_received', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('last_main_seq_sent', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('last_received_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("role IN ('system_admin', 'finance', 'assistant_manager')",
                           name='ck_sync_device_states_role'),
        sa.CheckConstraint("status IN ('active', 'revoked')", name='ck_sync_device_states_status'),
        sa.CheckConstraint('last_counter_received >= 0 AND last_main_seq_sent >= 0',
                           name='ck_sync_device_states_counters'))
    op.create_table('sync_conflicts',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('device_id', sa.String(64), nullable=False),
        sa.Column('origin_counter', sa.BigInteger(), nullable=False),
        sa.Column('entity', sa.String(40), nullable=False),
        sa.Column('uid', sa.String(36), nullable=False),
        sa.Column('field', sa.String(80), nullable=False),
        sa.Column('reason', sa.String(40), nullable=False),
        sa.Column('device_old_value', sa.Text(), nullable=True),
        sa.Column('device_new_value', sa.Text(), nullable=True),
        sa.Column('main_value', sa.Text(), nullable=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('decided_by', sa.String(80), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('device_id', 'origin_counter', name='uq_sync_conflicts_device_counter'),
        sa.CheckConstraint(
            "reason IN ('same_field_changed', 'delete_against_edit', 'edit_on_deleted', 'create_on_deleted')",
            name='ck_sync_conflicts_reason'),
        sa.CheckConstraint("status IN ('pending', 'accepted', 'rejected')", name='ck_sync_conflicts_status'),
        sa.CheckConstraint('origin_counter >= 1', name='ck_sync_conflicts_counter'))
    op.create_index('ix_sync_conflicts_device_id', 'sync_conflicts', ['device_id'])
    op.create_table('sync_returned_sessions',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('device_id', sa.String(64), nullable=False),
        sa.Column('session_digest', sa.String(64), nullable=False),
        sa.Column('row_count', sa.Integer(), nullable=False),
        sa.Column('warning_json', sa.Text(), nullable=False),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(20), nullable=False, server_default='returned'),
        sa.Column('cleared_by', sa.String(80), nullable=True),
        sa.Column('cleared_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('session_digest', name='uq_sync_returned_sessions_digest'),
        sa.CheckConstraint("status IN ('returned', 'cleared', 'discarded')",
                           name='ck_sync_returned_sessions_status'),
        sa.CheckConstraint('row_count >= 1', name='ck_sync_returned_sessions_rows'))
    op.create_index('ix_sync_returned_sessions_device_id', 'sync_returned_sessions', ['device_id'])


def downgrade():
    bind = op.get_bind()
    for table in ('sync_conflicts', 'sync_returned_sessions', 'sync_device_states'):
        if bind.execute(sa.text(f'SELECT count(*) FROM {table}')).scalar_one():
            raise RuntimeError(f'Refusing downgrade: {table} rows exist.')
    op.drop_table('sync_returned_sessions')
    op.drop_table('sync_conflicts')
    op.drop_table('sync_device_states')
