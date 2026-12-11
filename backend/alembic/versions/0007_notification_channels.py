"""notification_channels, notifications.delivery_error (ADR-0010)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09 11:30:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = '0007'
down_revision: str | Sequence[str] | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('notification_channels',
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('enabled', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('min_level', sa.String(length=20), server_default='info', nullable=False),
    sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('secret_encrypted', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('kind')
    )
    op.add_column('notifications', sa.Column('delivery_error', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('notifications', 'delivery_error')
    op.drop_table('notification_channels')
