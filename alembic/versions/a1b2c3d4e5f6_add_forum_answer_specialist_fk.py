"""Add foreign key from forum_answers.specialist_id to specialists.id (D21-22).

Revision ID: a1b2c3d4e5f6
Revises: 15f3686d5775
Create Date: 2026-12-22 01:17:00.000000
"""

from typing import Sequence, Union

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "15f3686d5775"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_foreign_key(
        "fk_forum_answers_specialist_id_specialists",
        "forum_answers",
        "specialists",
        ["specialist_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_forum_answers_specialist_id_specialists",
        "forum_answers",
        type_="foreignkey",
    )

