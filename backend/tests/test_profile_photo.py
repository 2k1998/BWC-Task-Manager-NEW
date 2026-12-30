"""Profile photo upload, persistence, and serving.

Uses an isolated in-memory database and a temporary upload directory.
Never reads or writes the configured application database.
"""
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import DefaultClause, MetaData, create_engine, event, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api import profile
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.document import Document
from app.models.user import User
from app.models.user_profile import UserProfile

# 1x1 PNG
PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _make_user(email: str, user_type: str = "Agent") -> User:
    return User(
        id=uuid4(),
        email=email,
        username=email.split("@")[0],
        first_name="Test",
        last_name=user_type,
        hashed_password="unused",
        user_type=user_type,
        is_active=True,
    )


@pytest.fixture
def context(monkeypatch, tmp_path):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def setup_sqlite(connection, _):
        connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
        connection.execute("PRAGMA foreign_keys=ON")

    metadata = MetaData()
    for model in (User, UserProfile, Document):
        table = model.__table__.to_metadata(metadata)
        for column in table.columns:
            if column.server_default is not None:
                default = str(column.server_default.arg)
                if default == "gen_random_uuid()":
                    column.server_default = DefaultClause(text("(gen_random_uuid())"))
                elif default == "NOW()":
                    column.server_default = DefaultClause(text("CURRENT_TIMESTAMP"))
    metadata.create_all(engine)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(profile, "log_activity", lambda **_kwargs: None)

    with Session(engine, expire_on_commit=False) as db:
        owner = _make_user("owner@test.local")
        colleague = _make_user("colleague@test.local")
        db.add_all([owner, colleague])
        db.commit()

        app = FastAPI()
        app.include_router(profile.router)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: owner
        with TestClient(app) as client:
            yield client, db, owner, colleague, app
    engine.dispose()


def test_upload_profile_photo_persists_url_and_serves_image(context):
    client, db, owner, colleague, app = context

    response = client.post(
        "/profile/me/photo",
        files={"file": ("avatar.png", BytesIO(PNG_BYTES), "image/png")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["profile_photo_url"].startswith(f"/profile/{owner.id}/photo")

    stored = db.query(UserProfile).filter(UserProfile.user_id == owner.id).one()
    assert stored.profile_photo_url == body["profile_photo_url"]

    document = db.query(Document).filter(Document.source == "profile").one()
    assert document.uploaded_by_user_id == owner.id
    assert document.mime_type == "image/png"

    me = client.get("/profile/me")
    assert me.status_code == 200
    assert me.json()["profile_photo_url"] == body["profile_photo_url"]

    photo = client.get(f"/profile/{owner.id}/photo")
    assert photo.status_code == 200
    assert photo.headers["content-type"].startswith("image/png")
    assert photo.content == PNG_BYTES
    assert "inline" in photo.headers.get("content-disposition", "")

    app.dependency_overrides[get_current_user] = lambda: colleague
    colleague_view = client.get(f"/profile/{owner.id}/photo")
    assert colleague_view.status_code == 200
    assert colleague_view.content == PNG_BYTES


def test_put_profile_does_not_accept_arbitrary_photo_url(context):
    client, db, owner, _colleague, _app = context
    response = client.put(
        "/profile/me",
        json={"bio": "Hello", "profile_photo_url": "https://evil.example/avatar.png"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["bio"] == "Hello"
    assert response.json()["profile_photo_url"] is None
    stored = db.query(UserProfile).filter(UserProfile.user_id == owner.id).one()
    assert stored.profile_photo_url is None


def test_upload_rejects_non_image_and_oversize(context):
    client, _db, _owner, _colleague, _app = context

    bad_type = client.post(
        "/profile/me/photo",
        files={"file": ("notes.txt", BytesIO(b"not-an-image"), "text/plain")},
    )
    assert bad_type.status_code == 400
    assert "JPEG" in bad_type.json()["detail"]

    too_big = client.post(
        "/profile/me/photo",
        files={"file": ("avatar.png", BytesIO(PNG_BYTES + b"\x00" * (5 * 1024 * 1024)), "image/png")},
    )
    assert too_big.status_code == 413


def test_missing_profile_photo_returns_404(context):
    client, _db, owner, _colleague, _app = context
    response = client.get(f"/profile/{owner.id}/photo")
    assert response.status_code == 404
