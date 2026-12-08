"""projects, project_snapshots, dependency_cache (Phase 5, ADR-0007)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08 20:00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = '0005'
down_revision: str | Sequence[str] | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('projects',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('local_path', sa.String(length=1000), nullable=True),
    sa.Column('connection', sa.String(length=100), nullable=True),
    sa.Column('repo', sa.String(length=200), nullable=True),
    sa.Column('default_branch', sa.String(length=200), nullable=True),
    sa.Column('knowledge_source_id', sa.Uuid(), nullable=True),
    sa.Column('sync_status', sa.String(length=20), server_default='idle', nullable=False),
    sa.Column('sync_error', sa.Text(), nullable=True),
    sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['knowledge_source_id'], ['data_sources.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('project_snapshots',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('clock_timestamp()'), nullable=False),
    sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('summary', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_project_snapshots_project_created', 'project_snapshots', ['project_id', 'created_at'],
                    unique=False)
    op.create_table('dependency_cache',
    sa.Column('ecosystem', sa.String(length=20), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('latest', sa.String(length=100), nullable=True),
    sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('ecosystem', 'name')
    )


def downgrade() -> None:
    op.drop_table('dependency_cache')
    op.drop_index('ix_project_snapshots_project_created', table_name='project_snapshots')
    op.drop_table('project_snapshots')
    op.drop_table('projects')
