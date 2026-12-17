from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import Boolean, CheckConstraint, Column, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import Base


VISIBILITY_MODE_VALUES = ("busy_only", "show_titles")
MEETING_STATUS_VALUES = ("pending", "approved", "discuss", "declined")


class UserCalendarConnection(Base):
    """A user's link to an external calendar (inbound .ics URL) and/or the
    token for their outbound BWC .ics feed."""

    __tablename__ = "user_calendar_connections"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    provider_label = Column(Text, nullable=False)
    ics_url = Column(Text, nullable=True)
    feed_token = Column(String(64), nullable=True)
    visibility_mode = Column(
        String,
        server_default=sa.text("'busy_only'"),
        nullable=False,
    )
    is_active = Column(Boolean, server_default=sa.text("TRUE"), nullable=False)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    last_sync_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False)

    __table_args__ = (
        UniqueConstraint("feed_token", name="uq_user_calendar_connections_feed_token"),
        CheckConstraint(
            f"visibility_mode IN ({', '.join([repr(v) for v in VISIBILITY_MODE_VALUES])})",
            name="ck_user_calendar_connections_visibility",
        ),
    )


class ExternalCalendarEvent(Base):
    """A busy block imported from a user's external .ics calendar."""

    __tablename__ = "external_calendar_events"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )
    connection_id = Column(
        UUID(as_uuid=True),
        sa.ForeignKey("user_calendar_connections.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    external_uid = Column(Text, nullable=True)
    title = Column(Text, nullable=True)
    start_at = Column(DateTime(timezone=True), nullable=False)
    end_at = Column(DateTime(timezone=True), nullable=False)
    is_all_day = Column(Boolean, server_default=sa.text("FALSE"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False)


class CalendarMeeting(Base):
    """A meeting booked on a colleague's calendar, pending their approval."""

    __tablename__ = "calendar_meetings"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    location = Column(Text, nullable=True)
    start_at = Column(DateTime(timezone=True), nullable=False)
    end_at = Column(DateTime(timezone=True), nullable=False)
    organizer_user_id = Column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    target_user_id = Column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status = Column(String, server_default=sa.text("'pending'"), nullable=False)
    discuss_in_minutes = Column(Integer, nullable=True)
    response_note = Column(Text, nullable=True)
    approval_request_id = Column(
        UUID(as_uuid=True),
        sa.ForeignKey("approval_requests.id", ondelete="RESTRICT"),
        nullable=True,
    )
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=sa.text("NOW()"), nullable=False)

    __table_args__ = (
        CheckConstraint("end_at > start_at", name="ck_calendar_meetings_time_order"),
        CheckConstraint(
            f"status IN ({', '.join([repr(v) for v in MEETING_STATUS_VALUES])})",
            name="ck_calendar_meetings_status_valid",
        ),
    )
