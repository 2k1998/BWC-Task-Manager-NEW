"""Integration tests for the unified approvals workflow.

Covers the formal /approvals endpoints, the chat-embedded approval cards,
and the bidirectional sync between them (one ApprovalRequest row is the
single source of truth). Runs against the local dev database using
TestClient with a get_current_user override; all rows created here are
removed in the module fixture's teardown.
"""
from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.deps import get_current_user
from app.main import app
from app.models.activity_log import ActivityLog
from app.models.approval_request import ApprovalRequest
from app.models.chat_message import ChatMessage
from app.models.chat_thread import ChatThread
from app.models.chat_thread_member import ChatThreadMember
from app.models.notification import Notification
from app.models.user import User

client = TestClient(app)


def _make_user(db, suffix: str, user_type: str, parent_id=None) -> User:
    user = User(
        email=f"apprv_{suffix}_{uuid.uuid4().hex[:8]}@test.local",
        username=f"apprv_{suffix}_{uuid.uuid4().hex[:8]}",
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
    """One org (admin + two agents) and an outsider org (admin + agent)."""
    db = SessionLocal()
    created = {}
    try:
        admin = _make_user(db, "admin", "Admin")
        requester = _make_user(db, "requester", "Agent", parent_id=admin.id)
        receiver = _make_user(db, "receiver", "Agent", parent_id=admin.id)
        other_admin = _make_user(db, "otheradmin", "Admin")
        outsider = _make_user(db, "outsider", "Agent", parent_id=other_admin.id)
        db.commit()

        created = {
            "admin": admin,
            "requester": requester,
            "receiver": receiver,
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


def _create_approval(requester: User, receiver_id, **overrides):
    _as(requester)
    payload = {
        "receiver_user_id": str(receiver_id),
        "request_type": "General",
        "title": "Approve the new banner",
        "description": "Client wants it live tomorrow.",
    }
    payload.update(overrides)
    return client.post("/approvals", json=payload)


# ---------------------------------------------------------------------------
# Creation
# ---------------------------------------------------------------------------

def test_create_approval_returns_pending_with_chat_card(users):
    resp = _create_approval(users["requester"], users["receiver"].id)
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "pending"
    assert body["requester_name"] == "Requester Test"
    assert body["receiver_name"] == "Receiver Test"
    assert body["chat_thread_id"] is not None

    db = SessionLocal()
    try:
        card = (
            db.query(ChatMessage)
            .filter(ChatMessage.approval_request_id == uuid.UUID(body["id"]))
            .one()
        )
        assert card.message_type == "approval"
        assert card.approval_status == "pending"
        assert str(card.thread_id) == body["chat_thread_id"]
    finally:
        db.close()


def test_create_approval_reuses_direct_thread(users):
    first = _create_approval(users["requester"], users["receiver"].id).json()
    second = _create_approval(users["requester"], users["receiver"].id).json()
    assert first["chat_thread_id"] == second["chat_thread_id"]


def test_create_approval_to_self_rejected(users):
    resp = _create_approval(users["requester"], users["requester"].id)
    assert resp.status_code == 400


def test_create_approval_cross_org_rejected(users):
    resp = _create_approval(users["requester"], users["outsider"].id)
    assert resp.status_code == 403


def test_agent_can_request_approval_from_admin(users):
    """Assignability, not visibility, gates who can receive a request."""
    resp = _create_approval(users["requester"], users["admin"].id)
    assert resp.status_code == 201


def test_list_approvals_split_by_direction(users):
    approval_id = _create_approval(users["requester"], users["receiver"].id).json()["id"]

    _as(users["requester"])
    sent_ids = [a["id"] for a in client.get("/approvals").json()["sent_approvals"]]
    assert approval_id in sent_ids

    _as(users["receiver"])
    received_ids = [a["id"] for a in client.get("/approvals").json()["received_approvals"]]
    assert approval_id in received_ids

    _as(users["outsider"])
    outsider_lists = client.get("/approvals").json()
    assert approval_id not in [a["id"] for a in outsider_lists["sent_approvals"]]
    assert approval_id not in [a["id"] for a in outsider_lists["received_approvals"]]


# ---------------------------------------------------------------------------
# Responding: approve / discuss / decline
# ---------------------------------------------------------------------------

def test_requester_cannot_respond_to_own_request(users):
    approval_id = _create_approval(users["requester"], users["receiver"].id).json()["id"]
    _as(users["requester"])
    resp = client.post(f"/approvals/{approval_id}/respond", json={"status": "approved"})
    assert resp.status_code == 403


def test_outsider_gets_404_for_foreign_approval(users):
    approval_id = _create_approval(users["requester"], users["receiver"].id).json()["id"]
    _as(users["outsider"])
    resp = client.post(f"/approvals/{approval_id}/respond", json={"status": "approved"})
    assert resp.status_code == 404


def test_approve_syncs_chat_card_and_notifies_requester(users):
    approval_id = _create_approval(users["requester"], users["receiver"].id).json()["id"]

    _as(users["receiver"])
    resp = client.post(f"/approvals/{approval_id}/respond", json={"status": "approved"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "approved"
    assert resp.json()["resolved_at"] is not None

    db = SessionLocal()
    try:
        card = (
            db.query(ChatMessage)
            .filter(ChatMessage.approval_request_id == uuid.UUID(approval_id))
            .one()
        )
        assert card.approval_status == "approved"
        notification = (
            db.query(Notification)
            .filter(
                Notification.recipient_user_id == users["requester"].id,
                Notification.entity_id == approval_id,
            )
            .order_by(Notification.created_at.desc())
            .first()
        )
        assert notification is not None
    finally:
        db.close()


def test_discuss_sets_minutes_and_posts_follow_up(users):
    created = _create_approval(users["requester"], users["receiver"].id).json()

    _as(users["receiver"])
    resp = client.post(
        f"/approvals/{created['id']}/respond",
        json={"status": "discuss", "discuss_in_minutes": 15},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "discuss"
    assert body["discuss_in_minutes"] == 15

    db = SessionLocal()
    try:
        follow_up = (
            db.query(ChatMessage)
            .filter(
                ChatMessage.thread_id == uuid.UUID(created["chat_thread_id"]),
                ChatMessage.message_type == "system",
            )
            .order_by(ChatMessage.created_at.desc())
            .first()
        )
        assert follow_up is not None
        payload = json.loads(follow_up.message_text)
        assert payload["event"] == "approval_discuss"
        assert payload["minutes"] == 15
    finally:
        db.close()

    # Discuss is not terminal: the receiver can still approve afterwards.
    final = client.post(f"/approvals/{created['id']}/respond", json={"status": "approved"})
    assert final.status_code == 200
    assert final.json()["status"] == "approved"


def test_discuss_defaults_to_30_minutes(users):
    approval_id = _create_approval(users["requester"], users["receiver"].id).json()["id"]
    _as(users["receiver"])
    resp = client.post(f"/approvals/{approval_id}/respond", json={"status": "discuss"})
    assert resp.status_code == 200
    assert resp.json()["discuss_in_minutes"] == 30


def test_decline_stores_response_note_and_is_terminal(users):
    approval_id = _create_approval(users["requester"], users["receiver"].id).json()["id"]

    _as(users["receiver"])
    resp = client.post(
        f"/approvals/{approval_id}/respond",
        json={"status": "declined", "response_note": "Budget is frozen this quarter."},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "declined"
    assert resp.json()["response_note"] == "Budget is frozen this quarter."

    again = client.post(f"/approvals/{approval_id}/respond", json={"status": "approved"})
    assert again.status_code == 400


def test_legacy_approve_and_deny_aliases(users):
    approved_id = _create_approval(users["requester"], users["receiver"].id).json()["id"]
    declined_id = _create_approval(users["requester"], users["receiver"].id).json()["id"]

    _as(users["receiver"])
    assert client.post(f"/approvals/{approved_id}/approve").json()["status"] == "approved"
    assert client.post(f"/approvals/{declined_id}/deny").json()["status"] == "declined"


# ---------------------------------------------------------------------------
# Chat-side integration (cards backed by the same ApprovalRequest row)
# ---------------------------------------------------------------------------

def _create_dm_thread(creator: User, other: User) -> str:
    _as(creator)
    resp = client.post(
        "/chat/threads",
        json={"member_ids": [str(other.id)], "is_group": False},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_chat_approval_request_creates_formal_row(users):
    thread_id = _create_dm_thread(users["requester"], users["receiver"])

    _as(users["requester"])
    resp = client.post(
        f"/chat/threads/{thread_id}/approval-request",
        json={
            "request_type": "Expenses",
            "title": "Taxi receipts",
            "description": "45 EUR for the client visit",
        },
    )
    assert resp.status_code == 201
    message = resp.json()
    assert message["message_type"] == "approval"
    assert message["approval_request_id"] is not None

    _as(users["receiver"])
    received = client.get("/approvals").json()["received_approvals"]
    assert message["approval_request_id"] in [a["id"] for a in received]


def test_chat_free_form_type_normalized_to_other(users):
    thread_id = _create_dm_thread(users["requester"], users["receiver"])

    _as(users["requester"])
    resp = client.post(
        f"/chat/threads/{thread_id}/approval-request",
        json={"request_type": "Leave", "title": "Friday off", "description": "Need Friday off"},
    )
    assert resp.status_code == 201

    db = SessionLocal()
    try:
        approval = (
            db.query(ApprovalRequest)
            .filter(ApprovalRequest.id == uuid.UUID(resp.json()["approval_request_id"]))
            .one()
        )
        assert approval.request_type == "Other"
    finally:
        db.close()


def test_chat_card_response_resolves_formal_approval(users):
    thread_id = _create_dm_thread(users["requester"], users["receiver"])

    _as(users["requester"])
    message = client.post(
        f"/chat/threads/{thread_id}/approval-request",
        json={"request_type": "General", "title": "Push release", "description": "Release v2 tonight"},
    ).json()

    _as(users["receiver"])
    resp = client.patch(
        f"/chat/messages/{message['id']}/approval",
        json={"status": "approved"},
    )
    assert resp.status_code == 200
    assert resp.json()["approval_status"] == "approved"

    db = SessionLocal()
    try:
        approval = (
            db.query(ApprovalRequest)
            .filter(ApprovalRequest.id == uuid.UUID(message["approval_request_id"]))
            .one()
        )
        assert approval.status == "approved"
    finally:
        db.close()


def test_chat_card_sender_cannot_self_approve(users):
    thread_id = _create_dm_thread(users["requester"], users["receiver"])

    _as(users["requester"])
    message = client.post(
        f"/chat/threads/{thread_id}/approval-request",
        json={"request_type": "General", "title": "Self approve", "description": "Trying to self approve"},
    ).json()

    resp = client.patch(
        f"/chat/messages/{message['id']}/approval",
        json={"status": "approved"},
    )
    assert resp.status_code == 403


def test_formal_resolution_updates_chat_card_too(users):
    """Resolving from the /approvals page flips the chat card as well."""
    created = _create_approval(users["requester"], users["receiver"].id).json()

    _as(users["receiver"])
    client.post(f"/approvals/{created['id']}/respond", json={"status": "declined"})

    _as(users["requester"])
    messages = client.get(f"/chat/threads/{created['chat_thread_id']}/messages").json()[
        "messages"
    ]
    cards = [m for m in messages if m.get("approval_request_id") == created["id"]]
    assert cards and all(c["approval_status"] == "declined" for c in cards)
