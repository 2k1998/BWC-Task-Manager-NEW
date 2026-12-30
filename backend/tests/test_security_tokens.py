"""Unit tests for JWT creation and decoding (PyJWT)."""
from datetime import datetime, timedelta, timezone

import jwt

from app.core.config import settings
from app.core.security import create_access_token, create_refresh_token, decode_token


def test_access_token_round_trip():
    token = create_access_token({"sub": "user-123"})
    payload = decode_token(token)
    assert payload is not None
    assert payload["sub"] == "user-123"
    assert payload["type"] == "access"
    assert payload["jti"]


def test_refresh_token_remember_claim():
    payload = decode_token(create_refresh_token({"sub": "u"}, remember_me=True))
    assert payload["type"] == "refresh"
    assert payload["remember"] is True
    assert "remember" not in decode_token(create_refresh_token({"sub": "u"}))


def test_expired_token_is_rejected():
    token = jwt.encode(
        {"sub": "u", "exp": datetime.now(timezone.utc) - timedelta(seconds=5)},
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    assert decode_token(token) is None


def test_wrong_signature_is_rejected():
    token = jwt.encode({"sub": "u"}, "a-different-secret-key-of-enough-length!", algorithm="HS256")
    assert decode_token(token) is None


def test_none_algorithm_is_rejected():
    token = jwt.encode({"sub": "u"}, None, algorithm="none")
    assert decode_token(token) is None


def test_garbage_token_is_rejected():
    assert decode_token("not-a-jwt") is None
