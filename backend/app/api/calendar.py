from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.calendar import CalendarMeeting, ExternalCalendarEvent, UserCalendarConnection
from app.models.event import Event
from app.models.task import Task
from app.models.user import User
from app.schemas.calendar import (
    CalendarConnectionCreate,
    CalendarConnectionListResponse,
    CalendarConnectionResponse,
    CalendarConnectionUpdate,
    CalendarFeedLinkResponse,
    MeetingCreateRequest,
    MeetingListResponse,
    MeetingRespondRequest,
    MeetingResponse,
    ScheduleBlock,
    ScheduleResponse,
)
from app.utils.activity_logger import log_activity
from app.utils.approval_flow import create_approval_request, resolve_approval
from app.utils.chat_events import broadcast_message_updated, broadcast_new_message
from app.utils.hierarchy import get_assignable_user_ids, get_visible_user_ids
from app.utils.ics_sync import (
    IcsSyncError,
    generate_feed_token,
    generate_user_feed,
    normalize_ics_url,
    sync_connection,
)

router = APIRouter(prefix="/calendar", tags=["Calendar"])

STALE_SYNC_MINUTES = 10
BLOCKING_MEETING_STATUSES = ("pending", "approved", "discuss")


def _display_name(user: User | None) -> str | None:
    if not user:
        return None
    named = f"{(user.first_name or '').strip()} {(user.last_name or '').strip()}".strip()
    return named or user.email


def _assert_same_org(db: Session, current_user: User, target_user_id: UUID) -> None:
    if target_user_id == current_user.id:
        return
    assignable = set(get_assignable_user_ids(current_user, db))
    if target_user_id not in assignable:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only view calendars of members of your organization",
        )


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------


def _connection_response(connection: UserCalendarConnection) -> CalendarConnectionResponse:
    return CalendarConnectionResponse(
        id=connection.id,
        provider_label=connection.provider_label,
        ics_url=connection.ics_url,
        visibility_mode=connection.visibility_mode,
        is_active=connection.is_active,
        last_synced_at=connection.last_synced_at,
        last_sync_error=connection.last_sync_error,
        created_at=connection.created_at,
    )


@router.get("/connections", response_model=CalendarConnectionListResponse)
def list_connections(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    connections = (
        db.query(UserCalendarConnection)
        .filter(
            UserCalendarConnection.user_id == current_user.id,
            UserCalendarConnection.ics_url.is_not(None),
        )
        .order_by(UserCalendarConnection.created_at.asc())
        .all()
    )
    return CalendarConnectionListResponse(connections=[_connection_response(c) for c in connections])


@router.post("/connections", response_model=CalendarConnectionResponse, status_code=status.HTTP_201_CREATED)
def create_connection(
    payload: CalendarConnectionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        normalized_url = normalize_ics_url(payload.ics_url)
    except IcsSyncError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    connection = UserCalendarConnection(
        user_id=current_user.id,
        provider_label=payload.provider_label.strip(),
        ics_url=normalized_url,
        visibility_mode=payload.visibility_mode,
        is_active=True,
    )
    db.add(connection)
    db.commit()
    db.refresh(connection)

    # First sync is best-effort; errors are surfaced on the connection row.
    try:
        sync_connection(db, connection)
        db.refresh(connection)
    except IcsSyncError:
        db.refresh(connection)

    return _connection_response(connection)


@router.patch("/connections/{connection_id}", response_model=CalendarConnectionResponse)
def update_connection(
    connection_id: UUID,
    payload: CalendarConnectionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    connection = (
        db.query(UserCalendarConnection)
        .filter(
            UserCalendarConnection.id == connection_id,
            UserCalendarConnection.user_id == current_user.id,
        )
        .first()
    )
    if not connection:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Calendar connection not found")

    if payload.provider_label is not None:
        connection.provider_label = payload.provider_label.strip()
    if payload.ics_url is not None:
        try:
            connection.ics_url = normalize_ics_url(payload.ics_url)
        except IcsSyncError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if payload.visibility_mode is not None:
        connection.visibility_mode = payload.visibility_mode
    if payload.is_active is not None:
        connection.is_active = payload.is_active

    connection.updated_at = datetime.now(timezone.utc)
    db.add(connection)
    db.commit()
    db.refresh(connection)
    return _connection_response(connection)


@router.delete("/connections/{connection_id}", status_code=status.HTTP_200_OK)
def delete_connection(
    connection_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    connection = (
        db.query(UserCalendarConnection)
        .filter(
            UserCalendarConnection.id == connection_id,
            UserCalendarConnection.user_id == current_user.id,
        )
        .first()
    )
    if not connection:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Calendar connection not found")

    db.query(ExternalCalendarEvent).filter(
        ExternalCalendarEvent.connection_id == connection.id
    ).delete(synchronize_session=False)
    db.delete(connection)
    db.commit()
    return {"message": "Calendar connection removed"}


@router.post("/connections/{connection_id}/sync", response_model=CalendarConnectionResponse)
def sync_connection_now(
    connection_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    connection = (
        db.query(UserCalendarConnection)
        .filter(
            UserCalendarConnection.id == connection_id,
            UserCalendarConnection.user_id == current_user.id,
        )
        .first()
    )
    if not connection:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Calendar connection not found")

    try:
        sync_connection(db, connection)
    except IcsSyncError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    db.refresh(connection)
    return _connection_response(connection)


# ---------------------------------------------------------------------------
# Outbound BWC feed
# ---------------------------------------------------------------------------


@router.get("/feed-link", response_model=CalendarFeedLinkResponse)
def get_feed_link(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    holder = (
        db.query(UserCalendarConnection)
        .filter(
            UserCalendarConnection.user_id == current_user.id,
            UserCalendarConnection.feed_token.is_not(None),
        )
        .first()
    )
    if not holder:
        holder = UserCalendarConnection(
            user_id=current_user.id,
            provider_label="BWC Feed",
            ics_url=None,
            feed_token=generate_feed_token(),
            is_active=True,
        )
        db.add(holder)
        db.commit()
        db.refresh(holder)

    base_url = str(request.base_url).rstrip("/")
    return CalendarFeedLinkResponse(feed_url=f"{base_url}/calendar/export/{holder.feed_token}.ics")


@router.get("/export/{feed_token}.ics")
def export_feed(
    feed_token: str,
    db: Session = Depends(get_db),
):
    holder = (
        db.query(UserCalendarConnection)
        .filter(UserCalendarConnection.feed_token == feed_token)
        .first()
    )
    if not holder:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feed not found")

    user = db.query(User).filter(User.id == holder.user_id, User.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feed not found")

    content = generate_user_feed(db, user)
    return Response(
        content=content,
        media_type="text/calendar",
        headers={"Content-Disposition": 'attachment; filename="bwc-calendar.ics"'},
    )


# ---------------------------------------------------------------------------
# Unified schedule (free/busy)
# ---------------------------------------------------------------------------


def _refresh_stale_connections(db: Session, user_id: UUID) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=STALE_SYNC_MINUTES)
    stale = (
        db.query(UserCalendarConnection)
        .filter(
            UserCalendarConnection.user_id == user_id,
            UserCalendarConnection.is_active.is_(True),
            UserCalendarConnection.ics_url.is_not(None),
            or_(
                UserCalendarConnection.last_synced_at.is_(None),
                UserCalendarConnection.last_synced_at < cutoff,
            ),
        )
        .all()
    )
    for connection in stale:
        try:
            sync_connection(db, connection)
        except IcsSyncError:
            pass


@router.get("/schedule", response_model=ScheduleResponse)
def get_schedule(
    user_id: UUID | None = Query(None, description="Defaults to the current user"),
    from_date: datetime = Query(...),
    to_date: datetime = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    target_user_id = user_id or current_user.id
    _assert_same_org(db, current_user, target_user_id)

    target_user = db.query(User).filter(User.id == target_user_id, User.is_active.is_(True)).first()
    if not target_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if to_date <= from_date:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="to_date must be after from_date")

    is_self = target_user_id == current_user.id

    _refresh_stale_connections(db, target_user_id)

    blocks: list[ScheduleBlock] = []

    # 1. External .ics events (titles masked per connection privacy mode).
    external_rows = (
        db.query(ExternalCalendarEvent, UserCalendarConnection.visibility_mode)
        .join(UserCalendarConnection, UserCalendarConnection.id == ExternalCalendarEvent.connection_id)
        .filter(
            ExternalCalendarEvent.user_id == target_user_id,
            UserCalendarConnection.is_active.is_(True),
            ExternalCalendarEvent.start_at < to_date,
            ExternalCalendarEvent.end_at > from_date,
        )
        .all()
    )
    for row, visibility_mode in external_rows:
        masked = not is_self and visibility_mode == "busy_only"
        blocks.append(
            ScheduleBlock(
                id=str(row.id),
                source="external",
                title="Busy" if masked else (row.title or "Busy"),
                start_at=row.start_at,
                end_at=row.end_at,
                is_all_day=row.is_all_day,
                is_masked=masked,
                target_user_id=target_user_id,
            )
        )

    # 2. BWC meetings (pending/discuss slots are held so colleagues avoid them).
    organizers_by_id: dict = {}
    meetings = (
        db.query(CalendarMeeting)
        .filter(
            CalendarMeeting.deleted_at.is_(None),
            CalendarMeeting.status.in_(BLOCKING_MEETING_STATUSES),
            or_(
                CalendarMeeting.target_user_id == target_user_id,
                CalendarMeeting.organizer_user_id == target_user_id,
            ),
            CalendarMeeting.start_at < to_date,
            CalendarMeeting.end_at > from_date,
        )
        .all()
    )
    organizer_ids = {m.organizer_user_id for m in meetings}
    if organizer_ids:
        organizers_by_id = {
            u.id: u for u in db.query(User).filter(User.id.in_(list(organizer_ids))).all()
        }
    for meeting in meetings:
        blocks.append(
            ScheduleBlock(
                id=str(meeting.id),
                source="meeting",
                title=meeting.title,
                start_at=meeting.start_at,
                end_at=meeting.end_at,
                status=meeting.status,
                organizer_user_id=meeting.organizer_user_id,
                organizer_name=_display_name(organizers_by_id.get(meeting.organizer_user_id)),
                target_user_id=meeting.target_user_id,
                location=meeting.location,
                description=meeting.description,
                can_respond=(
                    meeting.target_user_id == current_user.id
                    and meeting.status in ("pending", "discuss")
                ),
            )
        )

    # 3. Task deadlines (all-day). Mask titles the viewer has no right to see.
    visible_ids = get_visible_user_ids(current_user, db)
    can_see_tasks = visible_ids is None or target_user_id in visible_ids
    tasks = (
        db.query(Task)
        .filter(
            Task.deleted_at.is_(None),
            Task.assigned_user_id == target_user_id,
            Task.status != "Completed",
            Task.deadline >= from_date.date(),
            Task.deadline <= to_date.date(),
        )
        .all()
    )
    for task in tasks:
        day_start = datetime.combine(task.deadline, datetime.min.time(), tzinfo=timezone.utc)
        blocks.append(
            ScheduleBlock(
                id=str(task.id),
                source="task",
                title=f"Task due: {task.title}" if can_see_tasks else "Task (Busy)",
                start_at=day_start,
                end_at=day_start + timedelta(days=1),
                is_all_day=True,
                is_masked=not can_see_tasks,
                target_user_id=target_user_id,
            )
        )

    # 4. Company events the user owns (events are public to all staff).
    events = (
        db.query(Event)
        .filter(
            Event.deleted_at.is_(None),
            Event.owner_user_id == target_user_id,
            Event.event_start_at < to_date,
            Event.event_start_at >= from_date,
        )
        .all()
    )
    for event in events:
        blocks.append(
            ScheduleBlock(
                id=str(event.id),
                source="event",
                title=event.title,
                start_at=event.event_start_at,
                end_at=event.event_start_at + timedelta(hours=1),
                location=event.location,
                target_user_id=target_user_id,
            )
        )

    blocks.sort(key=lambda b: b.start_at)

    return ScheduleResponse(
        user_id=target_user_id,
        user_name=_display_name(target_user) or "",
        from_date=from_date,
        to_date=to_date,
        blocks=blocks,
    )


# ---------------------------------------------------------------------------
# Meetings
# ---------------------------------------------------------------------------


def _meeting_response(meeting: CalendarMeeting, db: Session) -> MeetingResponse:
    organizer = db.query(User).filter(User.id == meeting.organizer_user_id).first()
    target = db.query(User).filter(User.id == meeting.target_user_id).first()
    return MeetingResponse(
        id=meeting.id,
        title=meeting.title,
        description=meeting.description,
        location=meeting.location,
        start_at=meeting.start_at,
        end_at=meeting.end_at,
        organizer_user_id=meeting.organizer_user_id,
        organizer_name=_display_name(organizer),
        target_user_id=meeting.target_user_id,
        target_name=_display_name(target),
        status=meeting.status,
        discuss_in_minutes=meeting.discuss_in_minutes,
        response_note=meeting.response_note,
        approval_request_id=meeting.approval_request_id,
        resolved_at=meeting.resolved_at,
        created_at=meeting.created_at,
    )


def _find_conflict(db: Session, target_user_id: UUID, start_at: datetime, end_at: datetime) -> str | None:
    """Return a human-readable conflict description, or None if the slot is free."""
    external = (
        db.query(ExternalCalendarEvent)
        .join(UserCalendarConnection, UserCalendarConnection.id == ExternalCalendarEvent.connection_id)
        .filter(
            ExternalCalendarEvent.user_id == target_user_id,
            UserCalendarConnection.is_active.is_(True),
            ExternalCalendarEvent.is_all_day.is_(False),
            ExternalCalendarEvent.start_at < end_at,
            ExternalCalendarEvent.end_at > start_at,
        )
        .first()
    )
    if external:
        return "The selected time overlaps an event on this user's external calendar"

    meeting = (
        db.query(CalendarMeeting)
        .filter(
            CalendarMeeting.deleted_at.is_(None),
            CalendarMeeting.status.in_(BLOCKING_MEETING_STATUSES),
            or_(
                CalendarMeeting.target_user_id == target_user_id,
                CalendarMeeting.organizer_user_id == target_user_id,
            ),
            CalendarMeeting.start_at < end_at,
            CalendarMeeting.end_at > start_at,
        )
        .first()
    )
    if meeting:
        return "The selected time overlaps another BWC meeting"

    return None


@router.get("/meetings", response_model=MeetingListResponse)
def list_meetings(
    from_date: datetime | None = Query(None),
    to_date: datetime | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(CalendarMeeting).filter(
        CalendarMeeting.deleted_at.is_(None),
        or_(
            CalendarMeeting.target_user_id == current_user.id,
            CalendarMeeting.organizer_user_id == current_user.id,
        ),
    )
    if from_date:
        query = query.filter(CalendarMeeting.end_at > from_date)
    if to_date:
        query = query.filter(CalendarMeeting.start_at < to_date)

    meetings = query.order_by(CalendarMeeting.start_at.asc()).all()
    return MeetingListResponse(meetings=[_meeting_response(m, db) for m in meetings])


@router.post("/meetings", response_model=MeetingResponse, status_code=status.HTTP_201_CREATED)
async def create_meeting(
    payload: MeetingCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _assert_same_org(db, current_user, payload.target_user_id)

    target = (
        db.query(User)
        .filter(User.id == payload.target_user_id, User.is_active.is_(True))
        .first()
    )
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target user not found")

    conflict = _find_conflict(db, payload.target_user_id, payload.start_at, payload.end_at)
    if conflict:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=conflict)

    is_self = payload.target_user_id == current_user.id

    meeting = CalendarMeeting(
        title=payload.title.strip(),
        description=payload.description,
        location=payload.location,
        start_at=payload.start_at,
        end_at=payload.end_at,
        organizer_user_id=current_user.id,
        target_user_id=payload.target_user_id,
        status="approved" if is_self else "pending",
        resolved_at=datetime.now(timezone.utc) if is_self else None,
    )
    db.add(meeting)
    db.flush()

    chat_message = None
    if not is_self:
        time_label = f"{payload.start_at.strftime('%Y-%m-%d %H:%M')} - {payload.end_at.strftime('%H:%M')} UTC"
        description_lines = [f"When: {time_label}"]
        if payload.location:
            description_lines.append(f"Where: {payload.location}")
        if payload.description:
            description_lines.append(payload.description)

        approval, chat_message = create_approval_request(
            db,
            requester=current_user,
            receiver_user_id=payload.target_user_id,
            request_type="Meeting",
            title=f"Meeting: {meeting.title}",
            description="\n".join(description_lines),
        )
        meeting.approval_request_id = approval.id
        db.add(meeting)

    log_activity(
        db=db,
        entity_type="CalendarMeeting",
        entity_id=str(meeting.id),
        action_type="CREATE",
        performed_by_user_id=str(current_user.id),
        old_value=None,
        new_value={
            "title": meeting.title,
            "start_at": meeting.start_at.isoformat(),
            "end_at": meeting.end_at.isoformat(),
            "target_user_id": str(meeting.target_user_id),
            "status": meeting.status,
        },
    )

    db.commit()
    db.refresh(meeting)

    if chat_message is not None:
        db.refresh(chat_message)
        await broadcast_new_message(chat_message)

    return _meeting_response(meeting, db)


@router.post("/meetings/{meeting_id}/respond", response_model=MeetingResponse)
async def respond_meeting(
    meeting_id: UUID,
    payload: MeetingRespondRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    meeting = (
        db.query(CalendarMeeting)
        .filter(CalendarMeeting.id == meeting_id, CalendarMeeting.deleted_at.is_(None))
        .first()
    )
    if not meeting:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found")

    if meeting.target_user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the meeting's recipient can respond",
        )

    if meeting.status not in ("pending", "discuss"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Meeting is already resolved")

    if meeting.approval_request_id:
        from app.models.approval_request import ApprovalRequest

        approval = (
            db.query(ApprovalRequest)
            .filter(ApprovalRequest.id == meeting.approval_request_id)
            .first()
        )
        if approval and approval.status in ("pending", "discuss"):
            to_broadcast = resolve_approval(
                db,
                approval=approval,
                actor=current_user,
                new_status=payload.status,
                discuss_in_minutes=payload.discuss_in_minutes,
                response_note=payload.response_note,
            )
            db.commit()
            db.refresh(meeting)
            for message in to_broadcast:
                db.refresh(message)
                if message.message_type == "approval":
                    await broadcast_message_updated(message)
                else:
                    await broadcast_new_message(message)
            return _meeting_response(meeting, db)

    now = datetime.now(timezone.utc)
    meeting.status = payload.status
    meeting.response_note = payload.response_note
    if payload.status == "discuss":
        meeting.discuss_in_minutes = payload.discuss_in_minutes or 30
        meeting.resolved_at = None
    else:
        meeting.resolved_at = now
    meeting.updated_at = now
    db.add(meeting)
    db.commit()
    db.refresh(meeting)
    return _meeting_response(meeting, db)


@router.delete("/meetings/{meeting_id}", status_code=status.HTTP_200_OK)
async def cancel_meeting(
    meeting_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    meeting = (
        db.query(CalendarMeeting)
        .filter(CalendarMeeting.id == meeting_id, CalendarMeeting.deleted_at.is_(None))
        .first()
    )
    if not meeting:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found")

    is_participant = current_user.id in (meeting.organizer_user_id, meeting.target_user_id)
    if not is_participant and current_user.user_type != "Admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the organizer, recipient, or an admin can cancel this meeting",
        )

    now = datetime.now(timezone.utc)
    meeting.deleted_at = now
    meeting.updated_at = now
    db.add(meeting)

    # A cancelled pending meeting also closes its approval card.
    to_broadcast = []
    if meeting.approval_request_id:
        from app.models.approval_request import ApprovalRequest
        from app.models.chat_message import ChatMessage

        approval = (
            db.query(ApprovalRequest)
            .filter(ApprovalRequest.id == meeting.approval_request_id)
            .first()
        )
        if approval and approval.status in ("pending", "discuss"):
            approval.status = "declined"
            approval.response_note = "Meeting cancelled"
            approval.resolved_at = now
            db.add(approval)
            cards = (
                db.query(ChatMessage)
                .filter(
                    ChatMessage.approval_request_id == approval.id,
                    ChatMessage.message_type == "approval",
                )
                .all()
            )
            for card in cards:
                card.approval_status = "declined"
                db.add(card)
                to_broadcast.append(card)

    log_activity(
        db=db,
        entity_type="CalendarMeeting",
        entity_id=str(meeting.id),
        action_type="DELETE",
        performed_by_user_id=str(current_user.id),
        old_value={"title": meeting.title, "status": meeting.status},
        new_value=None,
    )
    db.commit()

    for card in to_broadcast:
        db.refresh(card)
        await broadcast_message_updated(card)

    return {"message": "Meeting cancelled"}
