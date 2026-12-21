"""Add risk_tier, risk_hold, risk_events, and review_status to assessment_sessions (Phase 1: D22-03, D22-07, D22-16).

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-22 02:35:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "assessment_sessions",
        sa.Column("review_status", sa.String(length=32), nullable=False, server_default="pending_review"),
    )
    op.add_column(
        "assessment_sessions",
        sa.Column("risk_tier", sa.String(length=16), nullable=False, server_default="none"),
    )
    op.add_column(
        "assessment_sessions",
        sa.Column("risk_hold", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "assessment_sessions",
        sa.Column("risk_events", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("assessment_sessions", "risk_events")
    op.drop_column("assessment_sessions", "risk_hold")
    op.drop_column("assessment_sessions", "risk_tier")
    op.drop_column("assessment_sessions", "review_status")

