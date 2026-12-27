"""Initial schema: PostGIS extension and all 13 CivicTrack tables.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-27

Hand-reviewed against app/models. Creates the PostGIS extension, the
three enum types, all tables with CHECK/UNIQUE constraints, the GIST
spatial index, and the partial unique indexes (one current assignment
per complaint; one unresolved escalation per complaint).
"""

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    postgresql.ENUM(
        "SUBMITTED",
        "ASSIGNED",
        "IN_PROGRESS",
        "RESOLVED",
        "VERIFIED",
        "CLOSED",
        "REOPENED",
        "REJECTED",
        name="complaint_status",
    ).create(op.get_bind(), checkfirst=True)
    postgresql.ENUM("BEFORE", "AFTER", name="image_type").create(op.get_bind(), checkfirst=True)
    postgresql.ENUM("CITIZEN", "ADMIN", "OFFICER", "WORKER", name="user_role").create(
        op.get_bind(), checkfirst=True
    )
    op.create_table(
        "departments",
        sa.Column(
            "department_id",
            sa.Integer(),
            sa.Identity(always=False),
            nullable=False,
            primary_key=True,
        ),
        sa.Column("department_name", sa.String(length=120), unique=True, nullable=False),
        sa.Column("description", sa.String(length=None), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.create_table(
        "complaint_categories",
        sa.Column(
            "category_id", sa.Integer(), sa.Identity(always=False), nullable=False, primary_key=True
        ),
        sa.Column("category_name", sa.String(length=120), unique=True, nullable=False),
        sa.Column(
            "department_id",
            sa.Integer(),
            sa.ForeignKey("departments.department_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("sla_hours", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.CheckConstraint("sla_hours > 0", name="ck_categories_sla_hours_positive"),
    )
    op.create_table(
        "users",
        sa.Column(
            "user_id", sa.Integer(), sa.Identity(always=False), nullable=False, primary_key=True
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=255), unique=True, nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "role",
            postgresql.ENUM(
                "CITIZEN", "ADMIN", "OFFICER", "WORKER", name="user_role", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column(
            "department_id",
            sa.Integer(),
            sa.ForeignKey("departments.department_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role NOT IN ('OFFICER', 'WORKER') OR department_id IS NOT NULL",
            name="ck_users_department_required_for_staff",
        ),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_table(
        "audit_log",
        sa.Column(
            "log_id", sa.Integer(), sa.Identity(always=False), nullable=False, primary_key=True
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String(length=120), nullable=False),
        sa.Column("entity_type", sa.String(length=120), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_table(
        "complaints",
        sa.Column(
            "complaint_id",
            sa.Integer(),
            sa.Identity(always=False),
            nullable=False,
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "category_id",
            sa.Integer(),
            sa.ForeignKey("complaint_categories.category_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "department_id",
            sa.Integer(),
            sa.ForeignKey("departments.department_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=None), nullable=False),
        sa.Column("address_landmark", sa.String(length=255), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column(
            "location",
            geoalchemy2.Geography(geometry_type="POINT", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(
                "SUBMITTED",
                "ASSIGNED",
                "IN_PROGRESS",
                "RESOLVED",
                "VERIFIED",
                "CLOSED",
                "REOPENED",
                "REJECTED",
                name="complaint_status",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("sla_deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_overdue", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("reopen_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "latitude >= -90 AND latitude <= 90", name="ck_complaints_latitude_range"
        ),
        sa.CheckConstraint("reopen_count >= 0", name="ck_complaints_reopen_count_nonnegative"),
        sa.CheckConstraint(
            "longitude >= -180 AND longitude <= 180", name="ck_complaints_longitude_range"
        ),
    )
    op.create_index("idx_complaints_location", "complaints", ["location"], postgresql_using="gist")
    op.create_index("ix_complaints_category_status", "complaints", ["category_id", "status"])
    op.create_index("ix_complaints_department_id", "complaints", ["department_id"])
    op.create_index("ix_complaints_status", "complaints", ["status"])
    op.create_index("ix_complaints_user_id", "complaints", ["user_id"])
    op.create_table(
        "assignments",
        sa.Column(
            "assignment_id",
            sa.Integer(),
            sa.Identity(always=False),
            nullable=False,
            primary_key=True,
        ),
        sa.Column(
            "complaint_id",
            sa.Integer(),
            sa.ForeignKey("complaints.complaint_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "officer_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "worker_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.create_index(
        "uq_assignments_one_current_per_complaint",
        "assignments",
        ["complaint_id"],
        unique=True,
        postgresql_where=sa.text("is_current = true"),
    )
    op.create_table(
        "complaint_images",
        sa.Column(
            "image_id", sa.Integer(), sa.Identity(always=False), nullable=False, primary_key=True
        ),
        sa.Column(
            "complaint_id",
            sa.Integer(),
            sa.ForeignKey("complaints.complaint_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("image_url", sa.String(length=512), nullable=False),
        sa.Column(
            "image_type",
            postgresql.ENUM("BEFORE", "AFTER", name="image_type", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "uploaded_by",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "uploaded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_table(
        "complaint_links",
        sa.Column(
            "link_id", sa.Integer(), sa.Identity(always=False), nullable=False, primary_key=True
        ),
        sa.Column(
            "parent_complaint_id",
            sa.Integer(),
            sa.ForeignKey("complaints.complaint_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "linked_complaint_id",
            sa.Integer(),
            sa.ForeignKey("complaints.complaint_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "parent_complaint_id <> linked_complaint_id",
            name="ck_complaint_links_no_self_reference",
        ),
        sa.UniqueConstraint(
            "parent_complaint_id", "linked_complaint_id", name="uq_complaint_links_pair"
        ),
    )
    op.create_table(
        "escalations",
        sa.Column(
            "escalation_id",
            sa.Integer(),
            sa.Identity(always=False),
            nullable=False,
            primary_key=True,
        ),
        sa.Column(
            "complaint_id",
            sa.Integer(),
            sa.ForeignKey("complaints.complaint_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "escalated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=None), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "resolved_by",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "uq_escalations_one_unresolved_per_complaint",
        "escalations",
        ["complaint_id"],
        unique=True,
        postgresql_where=sa.text("resolved_at IS NULL"),
    )
    op.create_table(
        "feedback",
        sa.Column(
            "feedback_id", sa.Integer(), sa.Identity(always=False), nullable=False, primary_key=True
        ),
        sa.Column(
            "complaint_id",
            sa.Integer(),
            sa.ForeignKey("complaints.complaint_id", ondelete="CASCADE"),
            unique=True,
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comments", sa.String(length=None), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rating >= 1 AND rating <= 5", name="ck_feedback_rating_range"),
    )
    op.create_table(
        "notifications",
        sa.Column(
            "notification_id",
            sa.Integer(),
            sa.Identity(always=False),
            nullable=False,
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "complaint_id",
            sa.Integer(),
            sa.ForeignKey("complaints.complaint_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("message", sa.String(length=None), nullable=False),
        sa.Column("is_read", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_table(
        "status_history",
        sa.Column(
            "history_id", sa.Integer(), sa.Identity(always=False), nullable=False, primary_key=True
        ),
        sa.Column(
            "complaint_id",
            sa.Integer(),
            sa.ForeignKey("complaints.complaint_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "old_status",
            postgresql.ENUM(
                "SUBMITTED",
                "ASSIGNED",
                "IN_PROGRESS",
                "RESOLVED",
                "VERIFIED",
                "CLOSED",
                "REOPENED",
                "REJECTED",
                name="complaint_status",
                create_type=False,
            ),
            nullable=True,
        ),
        sa.Column(
            "new_status",
            postgresql.ENUM(
                "SUBMITTED",
                "ASSIGNED",
                "IN_PROGRESS",
                "RESOLVED",
                "VERIFIED",
                "CLOSED",
                "REOPENED",
                "REJECTED",
                name="complaint_status",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "updated_by",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("remarks", sa.String(length=None), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_table(
        "work_notes",
        sa.Column(
            "note_id", sa.Integer(), sa.Identity(always=False), nullable=False, primary_key=True
        ),
        sa.Column(
            "complaint_id",
            sa.Integer(),
            sa.ForeignKey("complaints.complaint_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("note", sa.String(length=None), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("work_notes")
    op.drop_table("status_history")
    op.drop_table("notifications")
    op.drop_table("feedback")
    op.drop_table("escalations")
    op.drop_table("complaint_links")
    op.drop_table("complaint_images")
    op.drop_table("assignments")
    op.drop_table("complaints")
    op.drop_table("audit_log")
    op.drop_table("users")
    op.drop_table("complaint_categories")
    op.drop_table("departments")
    postgresql.ENUM(
        "SUBMITTED",
        "ASSIGNED",
        "IN_PROGRESS",
        "RESOLVED",
        "VERIFIED",
        "CLOSED",
        "REOPENED",
        "REJECTED",
        name="complaint_status",
    ).drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM("BEFORE", "AFTER", name="image_type").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM("CITIZEN", "ADMIN", "OFFICER", "WORKER", name="user_role").drop(
        op.get_bind(), checkfirst=True
    )
    # The PostGIS extension is left installed; dropping it could affect
    # other databases/schemas sharing this PostgreSQL instance.
