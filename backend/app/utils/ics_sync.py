"""External calendar (.ics) sync + BWC .ics feed generation.

Inbound: fetch a user's private .ics URL (Google / Outlook / Apple all provide
one), expand recurring events, and mirror busy blocks into
external_calendar_events.

Outbound: build an RFC 5545 feed of the user's approved BWC meetings and task
deadlines, served via an unguessable feed token so phones and desktop
calendars can subscribe.

SSRF hardening: only https (webcal:// is normalized), DNS-resolved IPs must be
globally routable, redirects are re-validated per hop, 10s timeout, 5 MB cap.
"""
from __future__ import annotations

import ipaddress
import logging
import secrets
import socket
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlparse

import httpx
import icalendar
import recurring_ical_events
from sqlalchemy.orm import Session

from app.models.calendar import CalendarMeeting, ExternalCalendarEvent, UserCalendarConnection
from app.models.task import Task
from app.models.user import User

logger = logging.getLogger(__name__)

FETCH_TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
SYNC_WINDOW_PAST_DAYS = 7
SYNC_WINDOW_FUTURE_DAYS = 90


class IcsSyncError(Exception):
    """Raised when an .ics URL is invalid, unsafe, or cannot be fetched/parsed."""


def normalize_ics_url(url: str) -> str:
    cleaned = (url or "").strip()
    if cleaned.lower().startswith("webcal://"):
        cleaned = "https://" + cleaned[len("webcal://"):]
    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise IcsSyncError("Calendar URL must use https:// (or webcal://)")
    if not parsed.hostname:
        raise IcsSyncError("Calendar URL has no host")
    return cleaned


def _assert_public_host(hostname: str) -> None:
    try:
        infos = socket.getaddrinfo(hostname, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise IcsSyncError(f"Cannot resolve calendar host '{hostname}'") from exc

    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise IcsSyncError("Calendar URL points to a private or reserved network address")


def fetch_ics_text(url: str) -> str:
    """Fetch an .ics document, re-validating the host on every redirect hop."""
    current_url = normalize_ics_url(url)

    with httpx.Client(timeout=FETCH_TIMEOUT_SECONDS, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            parsed = urlparse(current_url)
            _assert_public_host(parsed.hostname)

            try:
                response = client.get(current_url)
            except httpx.HTTPError as exc:
                raise IcsSyncError(f"Failed to fetch calendar: {exc}") from exc

            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                if not location:
                    raise IcsSyncError("Calendar redirect without a location")
                current_url = normalize_ics_url(str(response.next_request.url) if response.next_request else location)
                continue

            if response.status_code != 200:
                raise IcsSyncError(f"Calendar returned HTTP {response.status_code}")

            if len(response.content) > MAX_RESPONSE_BYTES:
                raise IcsSyncError("Calendar file is too large (max 5 MB)")
            return response.text

    raise IcsSyncError("Too many redirects while fetching calendar")


def _to_utc(value) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, date):
        return datetime.combine(value, time.min, tzinfo=timezone.utc)
    raise IcsSyncError(f"Unsupported date value in calendar: {value!r}")


def parse_ics_events(
    ics_text: str,
    window_start: datetime,
    window_end: datetime,
) -> list[dict]:
    """Expand VEVENTs (including RRULE recurrences) into plain busy blocks."""
    try:
        calendar = icalendar.Calendar.from_ical(ics_text)
    except Exception as exc:
        raise IcsSyncError(f"Could not parse calendar file: {exc}") from exc

    try:
        occurrences = recurring_ical_events.of(calendar).between(window_start, window_end)
    except Exception as exc:
        raise IcsSyncError(f"Could not expand calendar events: {exc}") from exc

    blocks: list[dict] = []
    for component in occurrences:
        status_value = str(component.get("STATUS", "")).upper()
        if status_value == "CANCELLED":
            continue
        # TRANSPARENT events do not block time (e.g. all-day reminders).
        transparency = str(component.get("TRANSP", "OPAQUE")).upper()
        if transparency == "TRANSPARENT":
            continue

        dtstart = component.get("DTSTART")
        if dtstart is None:
            continue
        start_raw = dtstart.dt
        is_all_day = not isinstance(start_raw, datetime)
        start_at = _to_utc(start_raw)

        dtend = component.get("DTEND")
        if dtend is not None:
            end_at = _to_utc(dtend.dt)
        else:
            duration = component.get("DURATION")
            if duration is not None:
                end_at = start_at + duration.dt
            else:
                end_at = start_at + (timedelta(days=1) if is_all_day else timedelta(hours=1))

        if end_at <= start_at:
            end_at = start_at + timedelta(minutes=30)

        blocks.append(
            {
                "external_uid": str(component.get("UID", "")) or None,
                "title": str(component.get("SUMMARY", "")) or None,
                "start_at": start_at,
                "end_at": end_at,
                "is_all_day": is_all_day,
            }
        )
    return blocks


def sync_connection(db: Session, connection: UserCalendarConnection) -> int:
    """Refresh one connection's cached events. Commits; returns block count."""
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(days=SYNC_WINDOW_PAST_DAYS)
    window_end = now + timedelta(days=SYNC_WINDOW_FUTURE_DAYS)

    try:
        if not connection.ics_url:
            raise IcsSyncError("Connection has no calendar URL")
        ics_text = fetch_ics_text(connection.ics_url)
        blocks = parse_ics_events(ics_text, window_start, window_end)
    except IcsSyncError as exc:
        connection.last_sync_error = str(exc)
        connection.last_synced_at = now
        connection.updated_at = now
        db.add(connection)
        db.commit()
        raise

    db.query(ExternalCalendarEvent).filter(
        ExternalCalendarEvent.connection_id == connection.id
    ).delete(synchronize_session=False)

    for block in blocks:
        db.add(
            ExternalCalendarEvent(
                connection_id=connection.id,
                user_id=connection.user_id,
                external_uid=block["external_uid"],
                title=block["title"],
                start_at=block["start_at"],
                end_at=block["end_at"],
                is_all_day=block["is_all_day"],
            )
        )

    connection.last_sync_error = None
    connection.last_synced_at = now
    connection.updated_at = now
    db.add(connection)
    db.commit()
    return len(blocks)


def generate_feed_token() -> str:
    return secrets.token_hex(32)


def _feed_event(uid_suffix: str, summary: str, start_at: datetime, end_at: datetime, description: str | None = None, location: str | None = None) -> icalendar.Event:
    event = icalendar.Event()
    event.add("uid", f"{uid_suffix}@bwc-task-manager")
    event.add("summary", summary)
    event.add("dtstart", start_at.astimezone(timezone.utc))
    event.add("dtend", end_at.astimezone(timezone.utc))
    event.add("dtstamp", datetime.now(timezone.utc))
    if description:
        event.add("description", description)
    if location:
        event.add("location", location)
    return event


def generate_user_feed(db: Session, user: User) -> bytes:
    """Build the user's personal BWC .ics feed (approved meetings + task deadlines)."""
    calendar = icalendar.Calendar()
    calendar.add("prodid", "-//BWC Task Manager//Calendar Feed//EN")
    calendar.add("version", "2.0")
    calendar.add("x-wr-calname", "BWC Task Manager")

    meetings = (
        db.query(CalendarMeeting)
        .filter(
            CalendarMeeting.deleted_at.is_(None),
            CalendarMeeting.status == "approved",
            (CalendarMeeting.target_user_id == user.id)
            | (CalendarMeeting.organizer_user_id == user.id),
        )
        .all()
    )
    for meeting in meetings:
        calendar.add_component(
            _feed_event(
                f"meeting-{meeting.id}",
                meeting.title,
                meeting.start_at,
                meeting.end_at,
                description=meeting.description,
                location=meeting.location,
            )
        )

    tasks = (
        db.query(Task)
        .filter(
            Task.deleted_at.is_(None),
            Task.assigned_user_id == user.id,
            Task.status != "Completed",
        )
        .all()
    )
    for task in tasks:
        # Task deadlines are dates, so they export as all-day events.
        event = icalendar.Event()
        event.add("uid", f"task-{task.id}@bwc-task-manager")
        event.add("summary", f"Task due: {task.title}")
        event.add("dtstart", task.deadline)
        event.add("dtend", task.deadline + timedelta(days=1))
        event.add("dtstamp", datetime.now(timezone.utc))
        calendar.add_component(event)

    return calendar.to_ical()


def sync_all_active_connections() -> None:
    """Background job: refresh every active external calendar connection."""
    from app.core.database import SessionLocal

    db = SessionLocal()
    synced = 0
    failed = 0
    try:
        connections = (
            db.query(UserCalendarConnection)
            .filter(
                UserCalendarConnection.is_active.is_(True),
                UserCalendarConnection.ics_url.is_not(None),
            )
            .all()
        )
        for connection in connections:
            try:
                sync_connection(db, connection)
                synced += 1
            except IcsSyncError:
                failed += 1
            except Exception:
                failed += 1
                db.rollback()
                logger.exception("Unexpected error syncing calendar connection %s", connection.id)
        logger.info("External calendar sync finished: synced=%s failed=%s", synced, failed)
    finally:
        db.close()
