"""draft generation_meta

Revision ID: a4c9e2d17b30
Revises: 1affc8cbcfda
Create Date: 2026-11-12 10:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'a4c9e2d17b30'
down_revision: Union[str, None] = '1affc8cbcfda'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'tailored_drafts',
        sa.Column('generation_meta', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'{}'::jsonb"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column('tailored_drafts', 'generation_meta')
