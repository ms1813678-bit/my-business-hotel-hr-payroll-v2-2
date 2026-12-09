"""keep the device's full copy of a record on its conflict, so an accepted undelete can rebuild it

Revision ID: 0146_sync_conflict_snapshot
Revises: 0145_sync_device_tombstones
"""
import sqlalchemy as sa
from alembic import op

revision = '0146_sync_conflict_snapshot'
down_revision = '0145_sync_device_tombstones'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('sync_conflicts', sa.Column('record_snapshot', sa.Text(), nullable=True))


def downgrade():
    op.drop_column('sync_conflicts', 'record_snapshot')
