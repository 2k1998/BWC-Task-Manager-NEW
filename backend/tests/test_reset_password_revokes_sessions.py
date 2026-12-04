"""Admin "Reset Password" must sign the user out of every existing session.

Uses an isolated in-memory database; never reads or writes the configured
application database.
"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import DefaultClause, MetaData, create_engine, event, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api import admin_users, auth
from app.core.database import get_db
from app.core.deps import require_admin
from app.core.rate_limit import limiter
from app.core.security import create_refresh_token
from app.models.auth import AuthRefreshToken
from app.models.user import User


def _make_user(email, user_type):
    return User(
        id=uuid4(), email=email, username=email.split("@")[0],
        first_name="Test", last_name=user_type, hashed_password="unused",
        user_type=user_type, is_active=True,
    )


def _issue_refresh_token(db, user, remember_me):
    value = create_refresh_token(data={"sub": str(user.id)}, remember_me=remember_me)
    db.add(AuthRefreshToken(
        user_id=user.id,
        token=value,
        expires_at=datetime.now(timezone.utc) + timedelta(days=365),
    ))
    db.commit()
    return value


@pytest.fixture
def context(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def setup_sqlite(connection, _):
        connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
        connection.execute("PRAGMA foreign_keys=ON")

    # SQLite requires parentheses around function defaults. Clone metadata so
    # the application models and their PostgreSQL defaults stay untouched.
    metadata = MetaData()
    for model in (User, AuthRefreshToken):
        table = model.__table__.to_metadata(metadata)
        for column in table.columns:
            if column.server_default is not None:
                default = str(column.server_default.arg)
                if default == "gen_random_uuid()":
                    column.server_default = DefaultClause(text("(gen_random_uuid())"))
                elif default == "NOW()":
                    column.server_default = DefaultClause(text("CURRENT_TIMESTAMP"))
    metadata.create_all(engine)

    limiter_was_enabled = limiter.enabled
    limiter.enabled = False
    with Session(engine, expire_on_commit=False) as db:
        admin = _make_user("admin@test.local", "Admin")
        target = _make_user("target@test.local", "Agent")
        bystander = _make_user("bystander@test.local", "Agent")
        db.add_all([admin, target, bystander])
        db.commit()

        # create_audit_log passes string ids, which PostgreSQL coerces but
        # SQLite's UUID type rejects; capture the call instead.
        audit = []
        monkeypatch.setattr(admin_users, "create_audit_log", lambda **data: audit.append(data))

        app = FastAPI()
        app.state.limiter = limiter
        app.include_router(admin_users.router)
        app.include_router(auth.router)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[require_admin] = lambda: admin
        with TestClient(app) as client:
            yield client, db, admin, target, bystander, audit
    limiter.enabled = limiter_was_enabled
    engine.dispose()


def test_reset_password_revokes_all_refresh_tokens_of_that_user(context):
    client, db, _admin, target, bystander, _audit = context
    target_tokens = [
        _issue_refresh_token(db, target, remember_me=True),
        _issue_refresh_token(db, target, remember_me=False),
    ]
    bystander_token = _issue_refresh_token(db, bystander, remember_me=True)

    response = client.post(f"/admin/users/{target.id}/reset-password")
    assert response.status_code == 200, response.text
    assert response.json()["generated_password"]

    remaining = db.query(AuthRefreshToken).filter_by(user_id=target.id).count()
    assert remaining == 0

    # Old sessions can no longer be refreshed.
    for token in target_tokens:
        refreshed = client.post("/auth/refresh", json={"refresh_token": token})
        assert refreshed.status_code == 401, refreshed.text

    # Other users stay signed in.
    assert db.query(AuthRefreshToken).filter_by(token=bystander_token).count() == 1


def test_reset_password_audit_log_records_revoked_sessions(context):
    client, db, admin, target, _bystander, audit = context
    _issue_refresh_token(db, target, remember_me=True)
    _issue_refresh_token(db, target, remember_me=True)

    response = client.post(f"/admin/users/{target.id}/reset-password")
    assert response.status_code == 200, response.text

    assert len(audit) == 1
    entry = audit[0]
    assert entry["action"] == "reset_password"
    assert entry["admin_user_id"] == str(admin.id)
    assert entry["target_user_id"] == str(target.id)
    assert entry["after_state"] == {"password_reset": True, "sessions_revoked": 2}
