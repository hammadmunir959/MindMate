"""Add patient_consents and phi_access_logs tables (Stories 19, 21).

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-22 01:24:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "patient_consents",
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("consent_type", sa.String(length=64), nullable=False),
        sa.Column("policy_version", sa.String(length=32), nullable=False),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=True),
        sa.Column("updated_by", sa.String(length=100), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_patient_consents_patient_id"), "patient_consents", ["patient_id"], unique=False)
    op.create_index(op.f("ix_patient_consents_consent_type"), "patient_consents", ["consent_type"], unique=False)

    op.create_table(
        "phi_access_logs",
        sa.Column("actor_id", sa.UUID(), nullable=False),
        sa.Column(
            "actor_role",
            postgresql.ENUM("ADMIN", "PATIENT", "SPECIALIST", name="usertype", create_type=False),
            nullable=False,
        ),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=True),
        sa.Column("updated_by", sa.String(length=100), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_phi_access_logs_actor_id"), "phi_access_logs", ["actor_id"], unique=False)
    op.create_index(op.f("ix_phi_access_logs_resource_id"), "phi_access_logs", ["resource_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_phi_access_logs_resource_id"), table_name="phi_access_logs")
    op.drop_index(op.f("ix_phi_access_logs_actor_id"), table_name="phi_access_logs")
    op.drop_table("phi_access_logs")
    op.drop_index(op.f("ix_patient_consents_consent_type"), table_name="patient_consents")
    op.drop_index(op.f("ix_patient_consents_patient_id"), table_name="patient_consents")
    op.drop_table("patient_consents")

