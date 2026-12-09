"""remember a record main deleted, so a device cannot rebuild it

Revision ID: 0145_sync_device_tombstones
Revises: 0144_carry_expiry_due
"""
import sqlalchemy as sa
from alembic import op

revision = '0145_sync_device_tombstones'
down_revision = '0144_carry_expiry_due'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'sync_device_tombstones',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('entity', sa.String(length=40), nullable=False),
        sa.Column('uid', sa.String(length=64), nullable=False),
        sa.Column('deleted_main_seq', sa.BigInteger(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('entity', 'uid', name='uq_sync_device_tombstones_record'),
    )


def downgrade():
    op.drop_table('sync_device_tombstones')
