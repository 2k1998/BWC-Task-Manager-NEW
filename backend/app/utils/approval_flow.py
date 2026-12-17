"""Unified approval workflow shared by the /approvals, /chat, and /calendar routers.

One ApprovalRequest row is the source of truth. Chat approval cards
(chat_messages.approval_request_id) and calendar meetings
(calendar_meetings.approval_request_id) mirror its status.

All helpers add rows without committing; the calling endpoint commits and then
broadcasts the ChatMessage rows collected in the returned lists.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import sqlalchemy as sa
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models.approval_request import ApprovalRequest
from app.models.calendar import CalendarMeeting
from app.models.chat_message import ChatMessage
from app.models.chat_thread import ChatThread
from app.models.chat_thread_member import ChatThreadMember
from app.models.user import User
from app.utils.activity_logger import log_activity
from app.utils.notification_service import create_notification

PENDING_STATUSES = ("pending", "discuss")
TERMINAL_STATUSES = ("approved", "declined", "denied")
DEFAULT_DISCUSS_MINUTES = 30


def get_or_create_direct_thread(db: Session, user_a_id, user_b_id) -> ChatThread:
    """Find the 1-on-1 thread between two users, creating it if missing.

    Caller owns the transaction (rows are flushed, not committed).
    """
    existing = (
        db.query(ChatThread)
        .join(ChatThreadMember, ChatThreadMember.thread_id == ChatThread.id)
        .filter(
            ChatThread.is_group.is_(False),
            ChatThreadMember.user_id.in_([user_a_id, user_b_id]),
        )
        .group_by(ChatThread.id)
        .having(sa.func.count(sa.distinct(ChatThreadMember.user_id)) == 2)
        .first()
    )
    if existing:
        return existing

    thread = ChatThread(is_group=False, created_by=user_a_id)
    db.add(thread)
    db.flush()
    db.add(ChatThreadMember(thread_id=thread.id, user_id=user_a_id, role="owner"))
    db.add(ChatThreadMember(thread_id=thread.id, user_id=user_b_id, role="member"))
    db.flush()
    return thread


def post_approval_chat_card(db: Session, approval: ApprovalRequest) -> ChatMessage:
    """Insert the chat bubble that mirrors a formal approval request."""
    message = ChatMessage(
        thread_id=approval.chat_thread_id,
        sender_user_id=approval.requester_user_id,
        message_text=f"{approval.request_type}|{approval.title}|{approval.description or ''}",
        message_type="approval",
        approval_status=approval.status,
        approval_request_id=approval.id,
        is_read=False,
    )
    db.add(message)
    db.flush()
    return message


def create_approval_request(
    db: Session,
    *,
    requester: User,
    receiver_user_id,
    request_type: str,
    title: str,
    description: str | None,
) -> tuple[ApprovalRequest, ChatMessage]:
    """Create the approval row, its DM thread, chat card, and notification.

    Returns (approval, chat_message); caller commits then broadcasts the message.
    """
    thread = get_or_create_direct_thread(db, requester.id, receiver_user_id)

    approval = ApprovalRequest(
        requester_user_id=requester.id,
        receiver_user_id=receiver_user_id,
        request_type=request_type,
        title=title,
        description=description,
        status="pending",
        chat_thread_id=thread.id,
        resolved_at=None,
    )
    db.add(approval)
    db.flush()

    message = post_approval_chat_card(db, approval)

    log_activity(
        db=db,
        entity_type="ApprovalRequest",
        entity_id=str(approval.id),
        action_type="CREATE",
        performed_by_user_id=str(requester.id),
        old_value=None,
        new_value={
            "request_type": approval.request_type,
            "title": approval.title,
            "receiver_user_id": str(approval.receiver_user_id),
            "status": approval.status,
        },
    )
    create_notification(
        db=db,
        recipient_ids=[approval.receiver_user_id],
        actor_id=requester.id,
        entity_type="ApprovalRequest",
        entity_id=str(approval.id),
        title="Approval request received",
        message=f"'{approval.title}' requires your approval.",
        link=f"/approvals/{approval.id}",
        notification_type="ASSIGNMENT",
    )
    return approval, message


def resolve_approval(
    db: Session,
    *,
    approval: ApprovalRequest,
    actor: User,
    new_status: str,
    discuss_in_minutes: int | None = None,
    response_note: str | None = None,
) -> list[ChatMessage]:
    """Apply an approve / discuss / decline decision and sync every mirror.

    Returns chat messages to broadcast after the caller commits. The first
    entries are updated approval cards (message_updated); a system follow-up
    for 'discuss' is appended flagged via its message_type ('system').
    """
    if str(approval.receiver_user_id) != str(actor.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only receiver can resolve")

    if approval.status not in PENDING_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Approval is already resolved")

    if new_status not in ("approved", "discuss", "declined"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid status")

    old_status = approval.status
    now = datetime.now(timezone.utc)

    approval.status = new_status
    approval.response_note = response_note
    if new_status == "discuss":
        approval.discuss_in_minutes = discuss_in_minutes or DEFAULT_DISCUSS_MINUTES
        approval.resolved_at = None
    else:
        approval.resolved_at = now
    db.add(approval)

    to_broadcast: list[ChatMessage] = []

    # Sync chat approval cards.
    cards = (
        db.query(ChatMessage)
        .filter(ChatMessage.approval_request_id == approval.id, ChatMessage.message_type == "approval")
        .all()
    )
    for card in cards:
        card.approval_status = new_status
        db.add(card)
        to_broadcast.append(card)

    # Sync a linked calendar meeting, if any.
    meeting = (
        db.query(CalendarMeeting)
        .filter(CalendarMeeting.approval_request_id == approval.id, CalendarMeeting.deleted_at.is_(None))
        .first()
    )
    if meeting:
        meeting.status = new_status
        meeting.discuss_in_minutes = approval.discuss_in_minutes if new_status == "discuss" else None
        meeting.response_note = response_note
        meeting.resolved_at = approval.resolved_at
        meeting.updated_at = now
        db.add(meeting)

    # 'Discuss' posts a translated follow-up in the DM thread.
    if new_status == "discuss" and approval.chat_thread_id:
        follow_up = ChatMessage(
            thread_id=approval.chat_thread_id,
            sender_user_id=actor.id,
            message_text=json.dumps(
                {
                    "event": "approval_discuss",
                    "minutes": approval.discuss_in_minutes,
                    "title": approval.title,
                }
            ),
            message_type="system",
            approval_status=None,
            is_read=False,
        )
        db.add(follow_up)
        db.flush()
        to_broadcast.append(follow_up)

    log_activity(
        db=db,
        entity_type="ApprovalRequest",
        entity_id=str(approval.id),
        action_type="STATUS_CHANGE",
        performed_by_user_id=str(actor.id),
        old_value={"status": old_status},
        new_value={"status": new_status},
    )

    if new_status == "approved":
        notif_message = f"'{approval.title}' was approved. You can proceed."
    elif new_status == "declined":
        notif_message = f"'{approval.title}' was declined."
    else:
        notif_message = (
            f"'{approval.title}': let's discuss in {approval.discuss_in_minutes} minutes."
        )
    create_notification(
        db=db,
        recipient_ids=[approval.requester_user_id],
        actor_id=actor.id,
        entity_type="ApprovalRequest",
        entity_id=str(approval.id),
        title="Approval resolved" if new_status != "discuss" else "Approval needs a quick talk",
        message=notif_message,
        link=f"/approvals/{approval.id}",
        notification_type="STATUS_CHANGE",
    )

    return to_broadcast
