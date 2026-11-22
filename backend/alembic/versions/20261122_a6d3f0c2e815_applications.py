"""applications: tracking a job after it is approved

Revision ID: a6d3f0c2e815
Revises: f5a2c8e1b937
Create Date: 2026-11-22 10:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'a6d3f0c2e815'
down_revision: Union[str, None] = 'f5a2c8e1b937'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STATUSES = ('applied', 'interviewing', 'offer', 'rejected', 'withdrawn')


def upgrade() -> None:
    status = postgresql.ENUM(*STATUSES, name='application_status')
    status.create(op.get_bind())
    status_col = postgresql.ENUM(*STATUSES, name='application_status', create_type=False)

    op.create_table(
        'applications',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('job_id', sa.UUID(), nullable=False),
        sa.Column('draft_id', sa.UUID(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('pdf_path', sa.Text(), nullable=False),
        sa.Column('pdf_sha256', sa.String(length=64), nullable=False),
        sa.Column('pdf_filename', sa.String(length=200), nullable=False),
        sa.Column('status', status_col, server_default='applied', nullable=False),
        sa.Column('applied_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status_changed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('channel', sa.String(length=100), nullable=True),
        sa.Column('applied_url', sa.Text(), nullable=True),
        sa.Column('notes', sa.Text(), server_default='', nullable=False),
        sa.Column('follow_up_on', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], name=op.f('fk_applications_job_id_jobs'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(
            ['draft_id'], ['tailored_drafts.id'], name=op.f('fk_applications_draft_id_tailored_drafts'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_applications')),
        sa.UniqueConstraint('job_id', name=op.f('uq_applications_job_id')),
    )
    op.create_index('ix_applications_status', 'applications', ['status'])
    op.create_index('ix_applications_follow_up_on', 'applications', ['follow_up_on'])

    op.create_table(
        'application_events',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('application_id', sa.UUID(), nullable=False),
        sa.Column('status', status_col, nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('note', sa.Text(), server_default='', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('clock_timestamp()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['application_id'], ['applications.id'], name=op.f('fk_application_events_application_id_applications'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_application_events')),
    )
    op.create_index('ix_application_events_application_id', 'application_events', ['application_id', 'at'])


def downgrade() -> None:
    op.drop_index('ix_application_events_application_id', table_name='application_events')
    op.drop_table('application_events')
    op.drop_index('ix_applications_follow_up_on', table_name='applications')
    op.drop_index('ix_applications_status', table_name='applications')
    op.drop_table('applications')
    postgresql.ENUM(name='application_status').drop(op.get_bind())
