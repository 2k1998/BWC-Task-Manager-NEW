from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import CheckConstraint, Column, DateTime, Integer, Text
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import Base


REQUEST_TYPE_VALUES = ("General", "Expenses", "Task", "Project", "Purchase", "Meeting", "Other")
# 'denied' is kept for legacy rows; new rejections are stored as 'declined'.
APPROVAL_STATUS_VALUES = ("pending", "approved", "discuss", "declined", "denied")


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )

    requester_user_id = Column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    receiver_user_id = Column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    request_type = Column(Text, nullable=False)
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)

    status = Column(
        Text,
        server_default=sa.text("'pending'"),
        nullable=False,
    )

    discuss_in_minutes = Column(Integer, nullable=True)
    response_note = Column(Text, nullable=True)
    chat_thread_id = Column(
        UUID(as_uuid=True),
        sa.ForeignKey("chat_threads.id", ondelete="RESTRICT"),
        nullable=True,
    )

    resolved_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=sa.text("NOW()"),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint(
            f"request_type IN ({', '.join([repr(v) for v in REQUEST_TYPE_VALUES])})",
            name="ck_approval_request_type_valid",
        ),
        CheckConstraint(
            f"status IN ({', '.join([repr(v) for v in APPROVAL_STATUS_VALUES])})",
            name="ck_approval_request_status_valid",
        ),
    )

