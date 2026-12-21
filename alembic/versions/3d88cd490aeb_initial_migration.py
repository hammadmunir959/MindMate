"""Initial migration: core user and assessment tables (D21-23).

Revision ID: 3d88cd490aeb
Revises:
Create Date: 2026-05-01 03:34:15.145566
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "3d88cd490aeb"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create core enums and base tables (admins, patients, specialists, assessment_sessions)."""
    op.execute(sa.text("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'usertype') THEN
                CREATE TYPE usertype AS ENUM ('ADMIN', 'PATIENT', 'SPECIALIST');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'genderenum') THEN
                CREATE TYPE genderenum AS ENUM ('MALE', 'FEMALE', 'PREFER_NOT_TO_SAY', 'OTHER');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'adminroleenum') THEN
                CREATE TYPE adminroleenum AS ENUM ('SUPER_ADMIN', 'ADMIN');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'accountstatusenum') THEN
                CREATE TYPE accountstatusenum AS ENUM ('ACTIVE', 'INACTIVE', 'SUSPENDED', 'ARCHIVED');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'specialisttypeenum') THEN
                CREATE TYPE specialisttypeenum AS ENUM ('PSYCHIATRIST', 'PSYCHOLOGIST', 'COUNSELOR', 'THERAPIST', 'SOCIAL_WORKER');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'availabilitystatusenum') THEN
                CREATE TYPE availabilitystatusenum AS ENUM ('ACCEPTING_NEW_PATIENTS', 'WAITLIST_ONLY', 'NOT_ACCEPTING_NEW_PATIENTS', 'TEMPORARILY_UNAVAILABLE');
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'approvalstatusenum') THEN
                CREATE TYPE approvalstatusenum AS ENUM ('PENDING', 'APPROVED', 'REJECTED', 'SUSPENDED', 'UNDER_REVIEW');
            END IF;
        END
        $$;
    """))

    op.create_table(
        "admins",
        sa.Column("user_type", postgresql.ENUM("ADMIN", "PATIENT", "SPECIALIST", name="usertype", create_type=False), nullable=False),
        sa.Column("first_name", sa.String(length=50), nullable=False),
        sa.Column("last_name", sa.String(length=50), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", postgresql.ENUM("SUPER_ADMIN", "ADMIN", name="adminroleenum", create_type=False), nullable=False),
        sa.Column("status", postgresql.ENUM("ACTIVE", "INACTIVE", "SUSPENDED", "ARCHIVED", name="accountstatusenum", create_type=False), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=True),
        sa.Column("updated_by", sa.String(length=100), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_admins_email"), "admins", ["email"], unique=True)

    op.create_table(
        "patients",
        sa.Column("user_type", postgresql.ENUM("ADMIN", "PATIENT", "SPECIALIST", name="usertype", create_type=False), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("gender", postgresql.ENUM("MALE", "FEMALE", "PREFER_NOT_TO_SAY", "OTHER", name="genderenum", create_type=False), nullable=False),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("country", sa.String(length=100), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("hashed_password", sa.String(), nullable=True),
        sa.Column("account_status", postgresql.ENUM("ACTIVE", "INACTIVE", "SUSPENDED", "ARCHIVED", name="accountstatusenum", create_type=False), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=True),
        sa.Column("is_verified", sa.Boolean(), nullable=True),
        sa.Column("verification_otp", sa.String(length=10), nullable=True),
        sa.Column("otp_created_at", sa.DateTime(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=True),
        sa.Column("updated_by", sa.String(length=100), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_patients_email"), "patients", ["email"], unique=True)

    op.create_table(
        "specialists",
        sa.Column("user_type", postgresql.ENUM("ADMIN", "PATIENT", "SPECIALIST", name="usertype", create_type=False), nullable=False),
        sa.Column("first_name", sa.String(length=100), nullable=False),
        sa.Column("last_name", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("cnic_number", sa.String(length=15), nullable=True),
        sa.Column("gender", postgresql.ENUM("MALE", "FEMALE", "PREFER_NOT_TO_SAY", "OTHER", name="genderenum", create_type=False), nullable=True),
        sa.Column("hashed_password", sa.String(length=128), nullable=True),
        sa.Column("specialist_type", postgresql.ENUM("PSYCHIATRIST", "PSYCHOLOGIST", "COUNSELOR", "THERAPIST", "SOCIAL_WORKER", name="specialisttypeenum", create_type=False), nullable=True),
        sa.Column("years_experience", sa.Integer(), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("clinic_name", sa.String(length=200), nullable=True),
        sa.Column("country", sa.String(length=100), nullable=True),
        sa.Column("consultation_fee", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("languages_spoken", sa.JSON(), nullable=True),
        sa.Column("availability_status", postgresql.ENUM("ACCEPTING_NEW_PATIENTS", "WAITLIST_ONLY", "NOT_ACCEPTING_NEW_PATIENTS", "TEMPORARILY_UNAVAILABLE", name="availabilitystatusenum", create_type=False), nullable=False),
        sa.Column("approval_status", postgresql.ENUM("PENDING", "APPROVED", "REJECTED", "SUSPENDED", "UNDER_REVIEW", name="approvalstatusenum", create_type=False), nullable=False),
        sa.Column("account_status", postgresql.ENUM("ACTIVE", "INACTIVE", "SUSPENDED", "ARCHIVED", name="accountstatusenum", create_type=False), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=True),
        sa.Column("verification_otp", sa.String(length=10), nullable=True),
        sa.Column("otp_created_at", sa.DateTime(), nullable=True),
        sa.Column("education_records", sa.JSON(), nullable=True),
        sa.Column("experience_records", sa.JSON(), nullable=True),
        sa.Column("specialties_in_mental_health", sa.JSON(), nullable=True),
        sa.Column("therapy_methods", sa.JSON(), nullable=True),
        sa.Column("documents", sa.JSON(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=True),
        sa.Column("updated_by", sa.String(length=100), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_specialists_email"), "specialists", ["email"], unique=True)

    op.create_table(
        "assessment_sessions",
        sa.Column("patient_id", sa.UUID(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("is_completed", sa.Boolean(), nullable=True),
        sa.Column("interview_summary", sa.String(), nullable=True),
        sa.Column("symptoms", sa.JSON(), nullable=True),
        sa.Column("conversation_history", sa.JSON(), nullable=True),
        sa.Column("clinical_report", sa.JSON(), nullable=True),
        sa.Column("diagnoser_results", sa.JSON(), nullable=True),
        sa.Column("treatment_plan", sa.JSON(), nullable=True),
        sa.Column("recommended_specialists", sa.JSON(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=True),
        sa.Column("updated_by", sa.String(length=100), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_assessment_sessions_session_id"), "assessment_sessions", ["session_id"], unique=False)


def downgrade() -> None:
    """Drop core tables created by initial migration."""
    op.drop_index(op.f("ix_assessment_sessions_session_id"), table_name="assessment_sessions")
    op.drop_table("assessment_sessions")
    op.drop_index(op.f("ix_specialists_email"), table_name="specialists")
    op.drop_table("specialists")
    op.drop_index(op.f("ix_patients_email"), table_name="patients")
    op.drop_table("patients")
    op.drop_index(op.f("ix_admins_email"), table_name="admins")
    op.drop_table("admins")
