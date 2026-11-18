"""prefilter score: jobs.prefilter_score, ingest_runs.rejected

Revision ID: e4b19c7d2a58
Revises: d7e2a9b4c615
Create Date: 2026-11-18 15:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e4b19c7d2a58'
down_revision: Union[str, None] = 'd7e2a9b4c615'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('jobs', sa.Column('prefilter_score', sa.SmallInteger(), nullable=True))
    op.add_column('ingest_runs', sa.Column('rejected', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('ingest_runs', 'rejected')
    op.drop_column('jobs', 'prefilter_score')
