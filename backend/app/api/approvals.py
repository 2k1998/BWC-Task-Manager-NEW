from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import or_
from pydantic import UUID4

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.models.approval_request import ApprovalRequest
from app.models.calendar import CalendarMeeting
from app.schemas.approval import (
    ApprovalCreateRequest,
    ApprovalListResponse,
    ApprovalRespondRequest,
    ApprovalResponse,
)
from app.utils.approval_flow import create_approval_request, resolve_approval
from app.utils.chat_events import broadcast_message_updated, broadcast_new_message
from app.utils.hierarchy import get_assignable_user_ids

router = APIRouter(prefix="/approvals", tags=["Approvals"])


def _display_name(user: User | None) -> str | None:
    if not user:
        return None
    named = f"{(user.first_name or '').strip()} {(user.last_name or '').strip()}".strip()
    return named or user.email


def _to_approval_response(
    approval: ApprovalRequest,
    db: Session,
    users_by_id: dict | None = None,
) -> ApprovalResponse:
    if users_by_id is not None:
        requester = users_by_id.get(approval.requester_user_id)
        receiver = users_by_id.get(approval.receiver_user_id)
    else:
        requester = db.query(User).filter(User.id == approval.requester_user_id).first()
        receiver = db.query(User).filter(User.id == approval.receiver_user_id).first()

    meeting_id = None
    if approval.request_type == "Meeting":
        meeting = (
            db.query(CalendarMeeting.id)
            .filter(CalendarMeeting.approval_request_id == approval.id)
            .first()
        )
        meeting_id = meeting[0] if meeting else None

    return ApprovalResponse(
        id=approval.id,
        requester_user_id=approval.requester_user_id,
        receiver_user_id=approval.receiver_user_id,
        requester_name=_display_name(requester),
        receiver_name=_display_name(receiver),
        request_type=approval.request_type,
        title=approval.title,
        description=approval.description,
        status=approval.status,
        discuss_in_minutes=approval.discuss_in_minutes,
        response_note=approval.response_note,
        chat_thread_id=approval.chat_thread_id,
        meeting_id=meeting_id,
        resolved_at=approval.resolved_at,
        created_at=approval.created_at,
    )


@router.post("", response_model=ApprovalResponse, status_code=status.HTTP_201_CREATED)
async def create_approval(
    approval_in: ApprovalCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if approval_in.receiver_user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot send an approval request to yourself",
        )

    receiver = (
        db.query(User)
        .filter(User.id == approval_in.receiver_user_id, User.is_active.is_(True))
        .first()
    )
    if not receiver:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Receiver user not found")

    assignable_ids = set(get_assignable_user_ids(current_user, db))
    if approval_in.receiver_user_id not in assignable_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only send approval requests to members of your organization",
        )

    approval, chat_message = create_approval_request(
        db,
        requester=current_user,
        receiver_user_id=approval_in.receiver_user_id,
        request_type=approval_in.request_type,
        title=approval_in.title,
        description=approval_in.description,
    )
    db.commit()
    db.refresh(approval)
    db.refresh(chat_message)

    await broadcast_new_message(chat_message)
    return _to_approval_response(approval, db)


@router.get("", response_model=ApprovalListResponse)
def list_approvals(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sent = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.requester_user_id == current_user.id)
        .order_by(ApprovalRequest.created_at.desc())
        .all()
    )
    received = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.receiver_user_id == current_user.id)
        .order_by(ApprovalRequest.created_at.desc())
        .all()
    )

    user_ids = {a.requester_user_id for a in sent + received} | {
        a.receiver_user_id for a in sent + received
    }
    users_by_id = {
        u.id: u for u in db.query(User).filter(User.id.in_(list(user_ids))).all()
    } if user_ids else {}

    return ApprovalListResponse(
        sent_approvals=[_to_approval_response(a, db, users_by_id) for a in sent],
        received_approvals=[_to_approval_response(a, db, users_by_id) for a in received],
    )


@router.get("/{id}", response_model=ApprovalResponse)
def get_approval(
    id: UUID4,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    approval = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.id == id,
            or_(
                ApprovalRequest.requester_user_id == current_user.id,
                ApprovalRequest.receiver_user_id == current_user.id,
            ),
        )
        .first()
    )
    if not approval:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")

    return _to_approval_response(approval, db)


def _get_participant_approval_or_404(db: Session, id, current_user: User) -> ApprovalRequest:
    approval = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.id == id,
            or_(
                ApprovalRequest.requester_user_id == current_user.id,
                ApprovalRequest.receiver_user_id == current_user.id,
            ),
        )
        .first()
    )
    if not approval:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found")
    return approval


async def _respond(
    db: Session,
    current_user: User,
    approval: ApprovalRequest,
    payload: ApprovalRespondRequest,
) -> ApprovalResponse:
    to_broadcast = resolve_approval(
        db,
        approval=approval,
        actor=current_user,
        new_status=payload.status,
        discuss_in_minutes=payload.discuss_in_minutes,
        response_note=payload.response_note,
    )
    db.commit()
    db.refresh(approval)

    for message in to_broadcast:
        db.refresh(message)
        if message.message_type == "approval":
            await broadcast_message_updated(message)
        else:
            await broadcast_new_message(message)

    return _to_approval_response(approval, db)


@router.post("/{id}/respond", response_model=ApprovalResponse)
async def respond_approval(
    id: UUID4,
    payload: ApprovalRespondRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    approval = _get_participant_approval_or_404(db, id, current_user)
    return await _respond(db, current_user, approval, payload)


@router.post("/{id}/approve", response_model=ApprovalResponse)
async def approve_approval(
    id: UUID4,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    approval = _get_participant_approval_or_404(db, id, current_user)
    return await _respond(db, current_user, approval, ApprovalRespondRequest(status="approved"))


@router.post("/{id}/deny", response_model=ApprovalResponse)
async def deny_approval(
    id: UUID4,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    approval = _get_participant_approval_or_404(db, id, current_user)
    return await _respond(db, current_user, approval, ApprovalRespondRequest(status="declined"))
