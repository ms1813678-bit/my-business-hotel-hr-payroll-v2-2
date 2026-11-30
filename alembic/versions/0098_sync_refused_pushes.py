"""Sync refused pushes (writer default; the need was relayed by the lead). Depends on 0097_insurance_entered_on. Adds two tables.

A push refused because of a restore (device epoch newer or older, counter ahead, epoch text mismatch) stores nothing on
main. These tables keep a NAMES-ONLY record so the administrator can see what the device had to re-enter by hand: device,
role, time, reason, and per row the entity, record uid, field name and operation. No value column exists, by design."""
from alembic import op
import sqlalchemy as sa

revision = '0098_sync_refused_pushes'
down_revision = '0097_insurance_entered_on'
branch_labels = None
depends_on = None

REASONS = ('device_epoch_newer', 'device_counter_ahead', 'device_epoch_older_decision_needed', 'epoch_mismatch')


def upgrade():
    op.create_table('sync_refused_pushes',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('device_id', sa.String(64), nullable=False),
        sa.Column('role', sa.String(20), nullable=False),
        sa.Column('reason', sa.String(64), nullable=False),
        sa.Column('device_epoch', sa.String(128), nullable=False, server_default=''),
        sa.Column('main_epoch', sa.String(128), nullable=False, server_default=''),
        sa.Column('max_origin_counter', sa.BigInteger(), nullable=False, server_default='0'),
        sa.Column('row_count', sa.Integer(), nullable=False),
        sa.Column('refused_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('status', sa.String(10), nullable=False, server_default='open'),
        sa.Column('reviewed_by', sa.String(80), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('device_id', 'reason', 'device_epoch', 'max_origin_counter', name='uq_sync_refused_pushes_retry'),
        sa.CheckConstraint("reason IN (%s)" % ", ".join("'%s'" % r for r in REASONS), name='ck_sync_refused_pushes_reason'),
        sa.CheckConstraint("status IN ('open', 'reviewed')", name='ck_sync_refused_pushes_status'),
        sa.CheckConstraint("(status = 'open') = (reviewed_by IS NULL AND reviewed_at IS NULL)", name='ck_sync_refused_pushes_reviewed'))
    op.create_index('ix_sync_refused_pushes_open', 'sync_refused_pushes', ['status', 'refused_at'])
    op.create_table('sync_refused_push_rows',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('push_id', sa.BigInteger(), sa.ForeignKey('sync_refused_pushes.id', ondelete='CASCADE'), nullable=False),
        sa.Column('origin_counter', sa.BigInteger(), nullable=False),
        sa.Column('entity', sa.String(40), nullable=False),
        sa.Column('uid', sa.String(36), nullable=False),
        sa.Column('field', sa.String(80), nullable=False),
        sa.Column('op', sa.String(10), nullable=False),
        sa.CheckConstraint("op IN ('set', 'create', 'delete')", name='ck_sync_refused_push_rows_op'))
    op.create_index('ix_sync_refused_push_rows_push', 'sync_refused_push_rows', ['push_id'])


def downgrade():
    if op.get_bind().execute(sa.text('SELECT count(*) FROM sync_refused_pushes')).scalar_one():
        raise RuntimeError('Refusing downgrade: refused-push records exist.')
    op.drop_index('ix_sync_refused_push_rows_push', table_name='sync_refused_push_rows')
    op.drop_table('sync_refused_push_rows')
    op.drop_index('ix_sync_refused_pushes_open', table_name='sync_refused_pushes')
    op.drop_table('sync_refused_pushes')
