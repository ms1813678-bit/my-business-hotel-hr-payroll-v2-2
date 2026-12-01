"""Record whether an assistant answer was calculated by the system or written by the local model."""
from alembic import op
import sqlalchemy as sa

revision = '0111_ai_message_origin'
down_revision = '0110_branch_localized_names'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('ai_conversation_messages', sa.Column('origin', sa.String(10), nullable=True))
    op.create_check_constraint('ck_ai_message_origin', 'ai_conversation_messages',
                               "origin IS NULL OR origin IN ('system', 'model')")


def downgrade():
    op.drop_constraint('ck_ai_message_origin', 'ai_conversation_messages', type_='check')
    op.drop_column('ai_conversation_messages', 'origin')
