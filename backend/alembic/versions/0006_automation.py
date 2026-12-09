"""workflows, workflow_runs, notifications, tool_permissions (Phase 6, ADR-0008)

Mitgelieferte Workflows werden hier einmalig deaktiviert angelegt (vom Benutzer gelöschte bleiben gelöscht).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-08 21:00:00

"""
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = '0006'
down_revision: str | Sequence[str] | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Stand Phase 6 – bewusst kopiert statt importiert, damit die Migration stabil bleibt
BUILTIN = [
    ("daily_agenda", "Tägliche Kalenderübersicht", "0 7 * * *", {}),
    ("weekly_project_report", "Wöchentlicher Projektbericht", "0 8 * * 1", {"project_ids": []}),
    ("git_watch", "Git-Überwachung", "0 * * * *", {"project_ids": []}),
    ("new_documents", "Neue Dokumente", "0 18 * * *", {"source_ids": []}),
    ("outdated_dependencies", "Veraltete Abhängigkeiten", "0 9 * * 1", {"project_ids": [], "only_major": False}),
    ("open_tasks_reminder", "Erinnerung an offene Aufgaben", "0 17 * * *", {"include_due_today": True}),
    ("tasks_from_conversations", "Aufgaben aus Gesprächen", "0 20 * * *", {}),
]


def upgrade() -> None:
    workflows = op.create_table('workflows',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=50), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('enabled', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('schedule', sa.String(length=100), nullable=False),
    sa.Column('params', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('last_checked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('workflow_runs',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('workflow_id', sa.Uuid(), nullable=False),
    sa.Column('trigger', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('clock_timestamp()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['workflow_id'], ['workflows.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_workflow_runs_workflow_started', 'workflow_runs', ['workflow_id', 'started_at'], unique=False)
    op.create_table('notifications',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('clock_timestamp()'), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('level', sa.String(length=20), nullable=False),
    sa.Column('workflow_id', sa.Uuid(), nullable=True),
    sa.Column('approval_id', sa.Uuid(), nullable=True),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['approval_id'], ['approvals.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['workflow_id'], ['workflows.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_notifications_created_at', 'notifications', ['created_at'], unique=False)
    op.create_table('tool_permissions',
    sa.Column('tool', sa.String(length=100), nullable=False),
    sa.Column('mode', sa.String(length=20), nullable=False),
    sa.PrimaryKeyConstraint('tool')
    )
    op.bulk_insert(workflows, [
        {"id": uuid.uuid4(), "kind": kind, "name": name, "enabled": False, "schedule": schedule, "params": params}
        for kind, name, schedule, params in BUILTIN
    ])


def downgrade() -> None:
    op.drop_table('tool_permissions')
    op.drop_index('ix_notifications_created_at', table_name='notifications')
    op.drop_table('notifications')
    op.drop_index('ix_workflow_runs_workflow_started', table_name='workflow_runs')
    op.drop_table('workflow_runs')
    op.drop_table('workflows')
