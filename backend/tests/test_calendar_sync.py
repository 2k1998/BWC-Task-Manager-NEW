"""Tests for the synced calendar: .ics parsing, SSRF protection, the
/calendar schedule and meeting-booking endpoints, privacy masking, and the
exported BWC feed.

API tests run against the local dev database using TestClient with a
get_current_user override; all rows created here are removed in the module
fixture's teardown.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.deps import get_current_user
from app.main import app
from app.models.activity_log import ActivityLog
from app.models.approval_request import ApprovalRequest
from app.models.calendar import (
    CalendarMeeting,
    ExternalCalendarEvent,
    UserCalendarConnection,
)
from app.models.chat_message import ChatMessage
from app.models.chat_thread import ChatThread
from app.models.chat_thread_member import ChatThreadMember
from app.models.notification import Notification
from app.models.user import User
from app.utils.ics_sync import (
    IcsSyncError,
    fetch_ics_text,
    normalize_ics_url,
    parse_ics_events,
)

client = TestClient(app)


# ---------------------------------------------------------------------------
# Unit: URL normalization and SSRF protection
# ---------------------------------------------------------------------------

def test_webcal_url_normalized_to_https():
    assert normalize_ics_url("webcal://example.com/cal.ics") == "https://example.com/cal.ics"


def test_plain_http_url_rejected():
    with pytest.raises(IcsSyncError):
        normalize_ics_url("http://example.com/cal.ics")


@pytest.mark.parametrize(
    "url",
    [
        "https://localhost/cal.ics",
        "https://127.0.0.1/cal.ics",
        "https://192.168.1.10/cal.ics",
        "https://10.0.0.5/cal.ics",
        "https://169.254.169.254/latest/meta-data",
    ],
)
def test_fetch_rejects_private_and_loopback_hosts(url):
    with pytest.raises(IcsSyncError):
        fetch_ics_text(url)


# ---------------------------------------------------------------------------
# Unit: .ics parsing (plain, all-day, RRULE, cancelled, transparent)
# ---------------------------------------------------------------------------

SAMPLE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Test//Test//EN
BEGIN:VEVENT
UID:plain-1
DTSTART:20260105T100000Z
DTEND:20260105T110000Z
SUMMARY:Dentist
END:VEVENT
BEGIN:VEVENT
UID:allday-1
DTSTART;VALUE=DATE:20260106
DTEND;VALUE=DATE:20260107
SUMMARY:Conference day
END:VEVENT
BEGIN:VEVENT
UID:weekly-1
DTSTART:20260105T140000Z
DTEND:20260105T150000Z
RRULE:FREQ=WEEKLY;COUNT=3
SUMMARY:Weekly sync
END:VEVENT
BEGIN:VEVENT
UID:cancelled-1
DTSTART:20260105T160000Z
DTEND:20260105T170000Z
STATUS:CANCELLED
SUMMARY:Cancelled thing
END:VEVENT
BEGIN:VEVENT
UID:transparent-1
DTSTART:20260105T180000Z
DTEND:20260105T190000Z
TRANSP:TRANSPARENT
SUMMARY:Reminder only
END:VEVENT
END:VCALENDAR
"""


def test_parse_ics_expands_rrule_and_skips_non_blocking():
    window_start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    window_end = datetime(2026, 2, 1, tzinfo=timezone.utc)
    blocks = parse_ics_events(SAMPLE_ICS, window_start, window_end)

    titles = sorted(b["title"] for b in blocks)
    # 1 plain + 1 all-day + 3 weekly occurrences; cancelled and transparent skipped.
    assert len(blocks) == 5
    assert titles.count("Weekly sync") == 3
    assert "Cancelled thing" not in titles
    assert "Reminder only" not in titles

    all_day = [b for b in blocks if b["is_all_day"]]
    assert len(all_day) == 1 and all_day[0]["title"] == "Conference day"

    plain = next(b for b in blocks if b["title"] == "Dentist")
    assert plain["start_at"] == datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
    assert plain["end_at"] == datetime(2026, 1, 5, 11, 0, tzinfo=timezone.utc)


def test_parse_ics_garbage_raises():
    with pytest.raises(IcsSyncError):
        parse_ics_events(
            "not a calendar",
            datetime(2026, 1, 1, tzinfo=timezone.utc),
            datetime(2026, 2, 1, tzinfo=timezone.utc),
        )


# ---------------------------------------------------------------------------
# API fixtures
# ---------------------------------------------------------------------------

def _make_user(db, suffix: str, user_type: str, parent_id=None) -> User:
    user = User(
        email=f"cal_{suffix}_{uuid.uuid4().hex[:8]}@test.local",
        username=f"cal_{suffix}_{uuid.uuid4().hex[:8]}",
        first_name=suffix.capitalize(),
        last_name="Test",
        hashed_password="x" * 60,
        user_type=user_type,
        is_active=True,
        parent_id=parent_id,
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture(scope="module")
def users():
    """One org (admin=CEO + agent) and an outsider org."""
    db = SessionLocal()
    created = {}
    try:
        ceo = _make_user(db, "ceo", "Admin")
        agent = _make_user(db, "agent", "Agent", parent_id=ceo.id)
        other_admin = _make_user(db, "otheradmin", "Admin")
        outsider = _make_user(db, "outsider", "Agent", parent_id=other_admin.id)
        db.commit()

        created = {
            "ceo": ceo,
            "agent": agent,
            "other_admin": other_admin,
            "outsider": outsider,
        }
        for user in created.values():
            db.refresh(user)
        db.expunge_all()

        yield created
    finally:
        cleanup = SessionLocal()
        try:
            user_ids = [u.id for u in created.values()]
            cleanup.query(Notification).filter(
                Notification.recipient_user_id.in_(user_ids)
            ).delete(synchronize_session=False)
            cleanup.query(ActivityLog).filter(
                ActivityLog.performed_by_user_id.in_(user_ids)
            ).delete(synchronize_session=False)
            cleanup.query(CalendarMeeting).filter(
                CalendarMeeting.organizer_user_id.in_(user_ids)
            ).delete(synchronize_session=False)
            cleanup.query(ExternalCalendarEvent).filter(
                ExternalCalendarEvent.user_id.in_(user_ids)
            ).delete(synchronize_session=False)
            cleanup.query(UserCalendarConnection).filter(
                UserCalendarConnection.user_id.in_(user_ids)
            ).delete(synchronize_session=False)

            thread_ids = [
                row[0]
                for row in cleanup.query(ChatThreadMember.thread_id)
                .filter(ChatThreadMember.user_id.in_(user_ids))
                .distinct()
                .all()
            ]
            if thread_ids:
                cleanup.query(ChatMessage).filter(
                    ChatMessage.thread_id.in_(thread_ids)
                ).delete(synchronize_session=False)
            cleanup.query(ApprovalRequest).filter(
                ApprovalRequest.requester_user_id.in_(user_ids)
            ).delete(synchronize_session=False)
            if thread_ids:
                cleanup.query(ChatThreadMember).filter(
                    ChatThreadMember.thread_id.in_(thread_ids)
                ).delete(synchronize_session=False)
                cleanup.query(ChatThread).filter(ChatThread.id.in_(thread_ids)).delete(
                    synchronize_session=False
                )
            cleanup.query(User).filter(
                User.id.in_(user_ids), User.parent_id.isnot(None)
            ).delete(synchronize_session=False)
            cleanup.query(User).filter(User.id.in_(user_ids)).delete(
                synchronize_session=False
            )
            cleanup.commit()
        finally:
            cleanup.close()
        db.close()
        app.dependency_overrides.pop(get_current_user, None)


def _as(user: User) -> None:
    app.dependency_overrides[get_current_user] = lambda: user


def _add_external_event(
    db, user: User, title: str, start_at: datetime, end_at: datetime, visibility: str
):
    connection = (
        db.query(UserCalendarConnection)
        .filter(
            UserCalendarConnection.user_id == user.id,
            UserCalendarConnection.visibility_mode == visibility,
            UserCalendarConnection.ics_url.isnot(None),
        )
        .first()
    )
    if connection is None:
        connection = UserCalendarConnection(
            user_id=user.id,
            provider_label="Test",
            ics_url=f"https://example.com/{uuid.uuid4().hex}.ics",
            visibility_mode=visibility,
            is_active=True,
            last_synced_at=datetime.now(timezone.utc),
        )
        db.add(connection)
        db.flush()
    event = ExternalCalendarEvent(
        connection_id=connection.id,
        user_id=user.id,
        external_uid=f"evt-{uuid.uuid4().hex}",
        title=title,
        start_at=start_at,
        end_at=end_at,
        is_all_day=False,
    )
    db.add(event)
    db.commit()
    return event


def _schedule(viewer: User, target_id, start: datetime, end: datetime):
    _as(viewer)
    return client.get(
        "/calendar/schedule",
        params={
            "user_id": str(target_id),
            "from_date": start.isoformat(),
            "to_date": end.isoformat(),
        },
    )


def _day(days_ahead: int, hour: int) -> datetime:
    base = datetime.now(timezone.utc) + timedelta(days=days_ahead)
    return base.replace(hour=hour, minute=0, second=0, microsecond=0)


# ---------------------------------------------------------------------------
# Schedule visibility and privacy masking
# ---------------------------------------------------------------------------

def test_busy_only_external_event_masked_for_colleague(users):
    db = SessionLocal()
    try:
        _add_external_event(
            db, users["ceo"], "Board meeting", _day(2, 9), _day(2, 10), "busy_only"
        )
    finally:
        db.close()

    resp = _schedule(users["agent"], users["ceo"].id, _day(2, 0), _day(3, 0))
    assert resp.status_code == 200
    external = [b for b in resp.json()["blocks"] if b["source"] == "external"]
    assert external and all(b["title"] == "Busy" and b["is_masked"] for b in external)

    # The owner always sees their own titles.
    own = _schedule(users["ceo"], users["ceo"].id, _day(2, 0), _day(3, 0))
    own_titles = [b["title"] for b in own.json()["blocks"] if b["source"] == "external"]
    assert "Board meeting" in own_titles


def test_show_titles_external_event_visible_to_colleague(users):
    db = SessionLocal()
    try:
        _add_external_event(
            db, users["ceo"], "Open office hour", _day(3, 9), _day(3, 10), "show_titles"
        )
    finally:
        db.close()

    resp = _schedule(users["agent"], users["ceo"].id, _day(3, 0), _day(4, 0))
    titles = [b["title"] for b in resp.json()["blocks"] if b["source"] == "external"]
    assert "Open office hour" in titles


def test_schedule_cross_org_rejected(users):
    resp = _schedule(users["outsider"], users["ceo"].id, _day(1, 0), _day(2, 0))
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Meeting booking and the approval loop
# ---------------------------------------------------------------------------

def test_booking_on_busy_slot_conflicts(users):
    db = SessionLocal()
    try:
        _add_external_event(
            db, users["ceo"], "Investor call", _day(5, 11), _day(5, 12), "busy_only"
        )
    finally:
        db.close()

    _as(users["agent"])
    resp = client.post(
        "/calendar/meetings",
        json={
            "target_user_id": str(users["ceo"].id),
            "title": "Catch-up",
            "start_at": _day(5, 11).isoformat(),
            "end_at": _day(5, 12).isoformat(),
        },
    )
    assert resp.status_code == 409


def test_booking_free_slot_creates_pending_meeting_with_approval(users):
    _as(users["agent"])
    resp = client.post(
        "/calendar/meetings",
        json={
            "target_user_id": str(users["ceo"].id),
            "title": "Client strategy",
            "location": "Office",
            "start_at": _day(6, 9).isoformat(),
            "end_at": _day(6, 10).isoformat(),
        },
    )
    assert resp.status_code == 201
    meeting = resp.json()
    assert meeting["status"] == "pending"
    assert meeting["approval_request_id"] is not None

    db = SessionLocal()
    try:
        approval = (
            db.query(ApprovalRequest)
            .filter(ApprovalRequest.id == uuid.UUID(meeting["approval_request_id"]))
            .one()
        )
        assert approval.request_type == "Meeting"
        assert approval.status == "pending"
        assert str(approval.receiver_user_id) == str(users["ceo"].id)
    finally:
        db.close()

    # Pending meeting blocks the slot for everyone else.
    second = client.post(
        "/calendar/meetings",
        json={
            "target_user_id": str(users["ceo"].id),
            "title": "Competing meeting",
            "start_at": _day(6, 9, ).isoformat(),
            "end_at": _day(6, 10).isoformat(),
        },
    )
    assert second.status_code == 409


def test_self_booking_is_auto_approved(users):
    _as(users["ceo"])
    resp = client.post(
        "/calendar/meetings",
        json={
            "target_user_id": str(users["ceo"].id),
            "title": "Focus block",
            "start_at": _day(7, 14).isoformat(),
            "end_at": _day(7, 15).isoformat(),
        },
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "approved"
    assert resp.json()["approval_request_id"] is None


def test_meeting_respond_approves_and_syncs_approval(users):
    _as(users["agent"])
    meeting = client.post(
        "/calendar/meetings",
        json={
            "target_user_id": str(users["ceo"].id),
            "title": "Budget review",
            "start_at": _day(8, 9).isoformat(),
            "end_at": _day(8, 10).isoformat(),
        },
    ).json()

    # Only the target may respond.
    resp = client.post(
        f"/calendar/meetings/{meeting['id']}/respond", json={"status": "approved"}
    )
    assert resp.status_code == 403

    _as(users["ceo"])
    resp = client.post(
        f"/calendar/meetings/{meeting['id']}/respond", json={"status": "approved"}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "approved"

    db = SessionLocal()
    try:
        approval = (
            db.query(ApprovalRequest)
            .filter(ApprovalRequest.id == uuid.UUID(meeting["approval_request_id"]))
            .one()
        )
        assert approval.status == "approved"
    finally:
        db.close()


def test_approval_respond_syncs_meeting_back(users):
    """Resolving the linked approval from /approvals flips the meeting too."""
    _as(users["agent"])
    meeting = client.post(
        "/calendar/meetings",
        json={
            "target_user_id": str(users["ceo"].id),
            "title": "Quarterly plan",
            "start_at": _day(9, 9).isoformat(),
            "end_at": _day(9, 10).isoformat(),
        },
    ).json()

    _as(users["ceo"])
    resp = client.post(
        f"/approvals/{meeting['approval_request_id']}/respond",
        json={"status": "discuss", "discuss_in_minutes": 20},
    )
    assert resp.status_code == 200
    assert resp.json()["meeting_id"] == meeting["id"]

    db = SessionLocal()
    try:
        row = (
            db.query(CalendarMeeting)
            .filter(CalendarMeeting.id == uuid.UUID(meeting["id"]))
            .one()
        )
        assert row.status == "discuss"
        assert row.discuss_in_minutes == 20
    finally:
        db.close()


def test_cancel_meeting_declines_linked_pending_approval(users):
    _as(users["agent"])
    meeting = client.post(
        "/calendar/meetings",
        json={
            "target_user_id": str(users["ceo"].id),
            "title": "To be cancelled",
            "start_at": _day(10, 9).isoformat(),
            "end_at": _day(10, 10).isoformat(),
        },
    ).json()

    resp = client.delete(f"/calendar/meetings/{meeting['id']}")
    assert resp.status_code == 200

    db = SessionLocal()
    try:
        row = (
            db.query(CalendarMeeting)
            .filter(CalendarMeeting.id == uuid.UUID(meeting["id"]))
            .one()
        )
        assert row.deleted_at is not None
        approval = (
            db.query(ApprovalRequest)
            .filter(ApprovalRequest.id == uuid.UUID(meeting["approval_request_id"]))
            .one()
        )
        assert approval.status == "declined"
    finally:
        db.close()


def test_cross_org_booking_rejected(users):
    _as(users["outsider"])
    resp = client.post(
        "/calendar/meetings",
        json={
            "target_user_id": str(users["ceo"].id),
            "title": "Sneaky meeting",
            "start_at": _day(11, 9).isoformat(),
            "end_at": _day(11, 10).isoformat(),
        },
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# BWC feed export (.ics)
# ---------------------------------------------------------------------------

def test_feed_export_contains_approved_meetings_only(users):
    _as(users["ceo"])
    feed_url = client.get("/calendar/feed-link").json()["feed_url"]
    token = feed_url.rsplit("/", 1)[-1].removesuffix(".ics")

    # Unauthenticated access by token.
    app.dependency_overrides.pop(get_current_user, None)
    resp = client.get(f"/calendar/export/{token}.ics")
    assert resp.status_code == 200
    body = resp.text
    assert "BEGIN:VCALENDAR" in body
    assert "Focus block" in body  # self-booked, auto-approved
    assert "To be cancelled" not in body  # declined via cancellation


def test_feed_export_unknown_token_404():
    app.dependency_overrides.pop(get_current_user, None)
    resp = client.get(f"/calendar/export/{'0' * 64}.ics")
    assert resp.status_code == 404
