"""each user's Groq key and IMAP login, encrypted

Revision ID: d1a7c3e9f5b2
Revises: c8f2d5a1e7b4
Create Date: 2026-12-04 09:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'd1a7c3e9f5b2'
down_revision: Union[str, None] = 'c8f2d5a1e7b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'user_secrets',
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('ciphertext', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_secrets_user_id_users'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'name', name=op.f('pk_user_secrets')),
    )


def downgrade() -> None:
    op.drop_table('user_secrets')
