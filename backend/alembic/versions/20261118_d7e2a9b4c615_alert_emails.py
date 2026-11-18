"""alert_emails: job alert emails already read

Revision ID: d7e2a9b4c615
Revises: c3d81f5e6a42
Create Date: 2026-11-18 09:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd7e2a9b4c615'
down_revision: Union[str, None] = 'c3d81f5e6a42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'alert_emails',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('message_id', sa.String(length=500), nullable=False),
        sa.Column('board', sa.String(length=50), nullable=False),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('postings', sa.Integer(), server_default='0', nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('processed_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_alert_emails')),
        sa.UniqueConstraint('message_id', name=op.f('uq_alert_emails_message_id')),
    )


def downgrade() -> None:
    op.drop_table('alert_emails')
