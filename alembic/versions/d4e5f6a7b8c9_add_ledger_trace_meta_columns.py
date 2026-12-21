"""Add evidence_ledger, decision_trace, and engine_meta to assessment_sessions (Phase 2: D22-10).

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-22 03:08:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("assessment_sessions", sa.Column("evidence_ledger", sa.JSON(), nullable=True))
    op.add_column("assessment_sessions", sa.Column("decision_trace", sa.JSON(), nullable=True))
    op.add_column("assessment_sessions", sa.Column("engine_meta", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("assessment_sessions", "engine_meta")
    op.drop_column("assessment_sessions", "decision_trace")
    op.drop_column("assessment_sessions", "evidence_ledger")

