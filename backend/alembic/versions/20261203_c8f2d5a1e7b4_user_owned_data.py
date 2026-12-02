"""each user's own data: user_id on every owned table

Existing rows go to the admin: the user whose email is ADMIN_EMAIL, else the first admin,
else the first user. If there is data but no user yet, ADMIN_EMAIL is created as the admin
(the migration stops with an error when ADMIN_EMAIL is empty too).

Uniques that were global become per user: a job URL, a CV version, the active CV, a saved
setting and an alert email are unique for each user, not across users.

Revision ID: c8f2d5a1e7b4
Revises: b7e4a1d9c3f6
Create Date: 2026-12-03 09:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c8f2d5a1e7b4'
down_revision: Union[str, None] = 'b7e4a1d9c3f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ['master_cvs', 'jobs', 'tailored_drafts', 'applications', 'settings', 'alert_emails', 'ingest_runs']


def _admin_email() -> str:
    from app.core.config import Settings

    return Settings().admin_email.strip().lower()


def _owner(conn) -> str | None:
    has_data = any(conn.execute(sa.text(f'SELECT EXISTS (SELECT 1 FROM {t})')).scalar() for t in TABLES)
    if not has_data:
        return None
    email = _admin_email()
    row = conn.execute(
        sa.text(
            'SELECT id FROM users ORDER BY (email = :email) DESC, is_admin DESC, created_at, id LIMIT 1'
        ),
        {'email': email},
    ).first()
    if row is not None:
        return str(row[0])
    if not email:
        raise RuntimeError('There is data to give to an owner but no users: set ADMIN_EMAIL in .env and retry.')
    return str(
        conn.execute(
            sa.text('INSERT INTO users (email, is_admin) VALUES (:email, true) RETURNING id'), {'email': email}
        ).scalar()
    )


def upgrade() -> None:
    conn = op.get_bind()
    owner = _owner(conn)
    for table in TABLES:
        op.add_column(table, sa.Column('user_id', sa.UUID(), nullable=True))
        if owner is not None:
            conn.execute(sa.text(f'UPDATE {table} SET user_id = :owner'), {'owner': owner})
        op.alter_column(table, 'user_id', nullable=False)
        op.create_foreign_key(
            op.f(f'fk_{table}_user_id_users'), table, 'users', ['user_id'], ['id'], ondelete='CASCADE'
        )
        if table != 'settings':  # its primary key starts with user_id
            op.create_index(op.f(f'ix_{table}_user_id'), table, ['user_id'])

    op.drop_constraint('uq_jobs_source_url', 'jobs', type_='unique')
    op.create_unique_constraint('uq_jobs_user_id_source_url', 'jobs', ['user_id', 'source_url'])
    op.drop_constraint('uq_jobs_source_external_id', 'jobs', type_='unique')
    op.create_unique_constraint(
        'uq_jobs_user_id_source_external_id', 'jobs', ['user_id', 'source', 'external_id']
    )

    op.drop_index('uq_master_cvs_version', table_name='master_cvs')
    op.create_index('uq_master_cvs_user_id_version', 'master_cvs', ['user_id', 'version'], unique=True)
    op.drop_index('uq_master_cvs_single_active', table_name='master_cvs')
    op.create_index(
        'uq_master_cvs_single_active', 'master_cvs', ['user_id'], unique=True, postgresql_where=sa.text('is_active')
    )

    op.drop_constraint('pk_settings', 'settings', type_='primary')
    op.create_primary_key('pk_settings', 'settings', ['user_id', 'key'])

    op.drop_constraint('uq_alert_emails_message_id', 'alert_emails', type_='unique')
    op.create_unique_constraint('uq_alert_emails_user_id_message_id', 'alert_emails', ['user_id', 'message_id'])

    op.drop_index('ix_ingest_runs_source_started_at', table_name='ingest_runs')
    op.create_index(
        'ix_ingest_runs_user_id_source_started_at', 'ingest_runs', ['user_id', 'source', 'started_at']
    )


def downgrade() -> None:
    """Back to one set of data. Only safe while a single user owns everything."""
    op.drop_index('ix_ingest_runs_user_id_source_started_at', table_name='ingest_runs')
    op.create_index('ix_ingest_runs_source_started_at', 'ingest_runs', ['source', 'started_at'])

    op.drop_constraint('uq_alert_emails_user_id_message_id', 'alert_emails', type_='unique')
    op.create_unique_constraint('uq_alert_emails_message_id', 'alert_emails', ['message_id'])

    op.drop_constraint('pk_settings', 'settings', type_='primary')
    op.create_primary_key('pk_settings', 'settings', ['key'])

    op.drop_index('uq_master_cvs_single_active', table_name='master_cvs')
    op.create_index(
        'uq_master_cvs_single_active', 'master_cvs', ['is_active'], unique=True, postgresql_where=sa.text('is_active')
    )
    op.drop_index('uq_master_cvs_user_id_version', table_name='master_cvs')
    op.create_index('uq_master_cvs_version', 'master_cvs', ['version'], unique=True)

    op.drop_constraint('uq_jobs_user_id_source_external_id', 'jobs', type_='unique')
    op.create_unique_constraint('uq_jobs_source_external_id', 'jobs', ['source', 'external_id'])
    op.drop_constraint('uq_jobs_user_id_source_url', 'jobs', type_='unique')
    op.create_unique_constraint('uq_jobs_source_url', 'jobs', ['source_url'])

    for table in reversed(TABLES):
        if table != 'settings':
            op.drop_index(op.f(f'ix_{table}_user_id'), table_name=table)
        op.drop_constraint(op.f(f'fk_{table}_user_id_users'), table, type_='foreignkey')
        op.drop_column(table, 'user_id')
