"""032 — unified approvals (discuss status, chat link) + synced calendar tables.

- approval_requests: widen status/type CHECKs, add discuss_in_minutes,
  response_note, chat_thread_id; add lookup indexes.
- chat_messages: add approval_request_id FK linking chat approval cards to
  formal approval rows.
- user_calendar_connections / external_calendar_events / calendar_meetings:
  new tables backing the synced calendar + meeting booking feature.

Revision ID: 032_approvals_calendar_sync
Revises: 031_operations_training_depts
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "032_approvals_calendar_sync"
down_revision = "031_operations_training_depts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. approval_requests — new statuses/types + discuss metadata + chat link
    # ------------------------------------------------------------------
    op.drop_constraint("ck_approval_request_status_valid", "approval_requests", type_="check")
    op.create_check_constraint(
        "ck_approval_request_status_valid",
        "approval_requests",
        "status IN ('pending', 'approved', 'discuss', 'declined', 'denied')",
    )

    op.drop_constraint("ck_approval_request_type_valid", "approval_requests", type_="check")
    op.create_check_constraint(
        "ck_approval_request_type_valid",
        "approval_requests",
        "request_type IN ('General', 'Expenses', 'Task', 'Project', 'Purchase', 'Meeting', 'Other')",
    )

    op.add_column("approval_requests", sa.Column("discuss_in_minutes", sa.Integer(), nullable=True))
    op.add_column("approval_requests", sa.Column("response_note", sa.Text(), nullable=True))
    op.add_column(
        "approval_requests",
        sa.Column("chat_thread_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_approval_requests_chat_thread",
        "approval_requests", "chat_threads",
        ["chat_thread_id"], ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_approval_requests_receiver_status",
        "approval_requests",
        ["receiver_user_id", "status"],
    )
    op.create_index(
        "ix_approval_requests_requester_created",
        "approval_requests",
        ["requester_user_id", "created_at"],
    )

    # ------------------------------------------------------------------
    # 2. chat_messages — link approval cards to formal approval rows
    # ------------------------------------------------------------------
    op.add_column(
        "chat_messages",
        sa.Column("approval_request_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_chat_messages_approval_request",
        "chat_messages", "approval_requests",
        ["approval_request_id"], ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_chat_messages_approval_request_id",
        "chat_messages",
        ["approval_request_id"],
    )

    # ------------------------------------------------------------------
    # 3. user_calendar_connections
    # ------------------------------------------------------------------
    op.create_table(
        "user_calendar_connections",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True),
            primary_key=True, server_default=sa.text("gen_random_uuid()"), nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_label", sa.Text(), nullable=False),
        sa.Column("ics_url", sa.Text(), nullable=True),
        sa.Column("feed_token", sa.String(length=64), nullable=True),
        sa.Column(
            "visibility_mode", sa.String(),
            server_default=sa.text("'busy_only'"), nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("TRUE"), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("feed_token", name="uq_user_calendar_connections_feed_token"),
        sa.CheckConstraint(
            "visibility_mode IN ('busy_only', 'show_titles')",
            name="ck_user_calendar_connections_visibility",
        ),
    )
    op.create_index("ix_user_calendar_connections_user_id", "user_calendar_connections", ["user_id"])

    # ------------------------------------------------------------------
    # 4. external_calendar_events
    # ------------------------------------------------------------------
    op.create_table(
        "external_calendar_events",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True),
            primary_key=True, server_default=sa.text("gen_random_uuid()"), nullable=False,
        ),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_uid", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_all_day", sa.Boolean(), server_default=sa.text("FALSE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.ForeignKeyConstraint(["connection_id"], ["user_calendar_connections.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
    )
    op.create_index(
        "ix_external_calendar_events_user_window",
        "external_calendar_events",
        ["user_id", "start_at", "end_at"],
    )
    op.create_index(
        "ix_external_calendar_events_connection_id",
        "external_calendar_events",
        ["connection_id"],
    )

    # ------------------------------------------------------------------
    # 5. calendar_meetings
    # ------------------------------------------------------------------
    op.create_table(
        "calendar_meetings",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True),
            primary_key=True, server_default=sa.text("gen_random_uuid()"), nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organizer_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("discuss_in_minutes", sa.Integer(), nullable=True),
        sa.Column("response_note", sa.Text(), nullable=True),
        sa.Column("approval_request_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.ForeignKeyConstraint(["organizer_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["target_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["approval_request_id"], ["approval_requests.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("end_at > start_at", name="ck_calendar_meetings_time_order"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'discuss', 'declined')",
            name="ck_calendar_meetings_status_valid",
        ),
    )
    op.create_index(
        "ix_calendar_meetings_target_window",
        "calendar_meetings",
        ["target_user_id", "start_at", "end_at"],
    )
    op.create_index(
        "ix_calendar_meetings_organizer_window",
        "calendar_meetings",
        ["organizer_user_id", "start_at", "end_at"],
    )
    op.create_index(
        "ix_calendar_meetings_approval_request_id",
        "calendar_meetings",
        ["approval_request_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_calendar_meetings_approval_request_id", table_name="calendar_meetings")
    op.drop_index("ix_calendar_meetings_organizer_window", table_name="calendar_meetings")
    op.drop_index("ix_calendar_meetings_target_window", table_name="calendar_meetings")
    op.drop_table("calendar_meetings")

    op.drop_index("ix_external_calendar_events_connection_id", table_name="external_calendar_events")
    op.drop_index("ix_external_calendar_events_user_window", table_name="external_calendar_events")
    op.drop_table("external_calendar_events")

    op.drop_index("ix_user_calendar_connections_user_id", table_name="user_calendar_connections")
    op.drop_table("user_calendar_connections")

    op.drop_index("ix_chat_messages_approval_request_id", table_name="chat_messages")
    op.drop_constraint("fk_chat_messages_approval_request", "chat_messages", type_="foreignkey")
    op.drop_column("chat_messages", "approval_request_id")

    op.drop_index("ix_approval_requests_requester_created", table_name="approval_requests")
    op.drop_index("ix_approval_requests_receiver_status", table_name="approval_requests")
    op.drop_constraint("fk_approval_requests_chat_thread", "approval_requests", type_="foreignkey")
    op.drop_column("approval_requests", "chat_thread_id")
    op.drop_column("approval_requests", "response_note")
    op.drop_column("approval_requests", "discuss_in_minutes")

    # Legacy rows may hold 'denied'; keep it valid on downgrade.
    op.drop_constraint("ck_approval_request_type_valid", "approval_requests", type_="check")
    op.create_check_constraint(
        "ck_approval_request_type_valid",
        "approval_requests",
        "request_type IN ('General', 'Expenses', 'Task', 'Project', 'Purchase')",
    )
    op.execute("UPDATE approval_requests SET status = 'denied' WHERE status = 'declined'")
    op.execute("UPDATE approval_requests SET status = 'pending' WHERE status = 'discuss'")
    op.drop_constraint("ck_approval_request_status_valid", "approval_requests", type_="check")
    op.create_check_constraint(
        "ck_approval_request_status_valid",
        "approval_requests",
        "status IN ('pending', 'approved', 'denied')",
    )
