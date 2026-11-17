"""ingestion: job source fields, dedupe key, ingest_runs

Revision ID: c3d81f5e6a42
Revises: a4c9e2d17b30
Create Date: 2026-11-17 09:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'c3d81f5e6a42'
down_revision: Union[str, None] = 'a4c9e2d17b30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

remote_scope = postgresql.ENUM('worldwide', 'region', 'country', 'onsite', 'unknown', name='remote_scope')


def upgrade() -> None:
    remote_scope.create(op.get_bind())
    op.add_column('jobs', sa.Column('external_id', sa.String(length=200), nullable=True))
    op.add_column('jobs', sa.Column('posted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('jobs', sa.Column('employment_type', sa.String(length=30), nullable=True))
    op.add_column('jobs', sa.Column('remote_scope', postgresql.ENUM(name='remote_scope', create_type=False), nullable=True))
    op.add_column('jobs', sa.Column('ingest_meta', postgresql.JSONB(astext_type=sa.Text()),
                                    server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column('jobs', sa.Column('dedupe_key', sa.String(length=500), nullable=True))
    op.create_index('ix_jobs_dedupe_key', 'jobs', ['dedupe_key'], unique=False)
    op.create_unique_constraint('uq_jobs_source_external_id', 'jobs', ['source', 'external_id'])

    # Backfill the key for existing jobs with the app's own function, so old and new rows match.
    from app.services.jobs import dedupe_key

    bind = op.get_bind()
    for id_, company, title in bind.execute(sa.text("SELECT id, company, title FROM jobs")).all():
        bind.execute(sa.text("UPDATE jobs SET dedupe_key = :k WHERE id = :id"),
                     {"k": dedupe_key(company, title), "id": id_})

    op.create_table('ingest_runs',
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('source', sa.String(length=50), nullable=False),
    sa.Column('trigger', sa.String(length=20), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('fetched', sa.Integer(), server_default='0', nullable=False),
    sa.Column('new', sa.Integer(), server_default='0', nullable=False),
    sa.Column('duplicate', sa.Integer(), server_default='0', nullable=False),
    sa.Column('filtered', sa.Integer(), server_default='0', nullable=False),
    sa.Column('errors', sa.Integer(), server_default='0', nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('ok', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ingest_runs'))
    )
    op.create_index('ix_ingest_runs_source_started_at', 'ingest_runs', ['source', 'started_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_ingest_runs_source_started_at', table_name='ingest_runs')
    op.drop_table('ingest_runs')
    op.drop_constraint('uq_jobs_source_external_id', 'jobs', type_='unique')
    op.drop_index('ix_jobs_dedupe_key', table_name='jobs')
    for col in ('dedupe_key', 'ingest_meta', 'remote_scope', 'employment_type', 'posted_at', 'external_id'):
        op.drop_column('jobs', col)
    remote_scope.drop(op.get_bind())
