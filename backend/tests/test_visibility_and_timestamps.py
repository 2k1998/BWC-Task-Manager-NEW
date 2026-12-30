"""DB-free unit tests for task visibility and callable timestamp defaults."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

from app.models.activity_log import ActivityLog
from app.models.notification import Notification
from app.utils.visibility import can_user_view_task


def _user(user_type: str = "Head"):
    return SimpleNamespace(id=uuid4(), user_type=user_type)


def _task(*, owner_id, assigned_id=None, team_id=None):
    return SimpleNamespace(
        owner_user_id=owner_id,
        assigned_user_id=assigned_id,
        assigned_team_id=team_id,
    )


def test_can_user_view_task_includes_descendant_owned_tasks():
    current = _user("Head")
    child_id = uuid4()
    task = _task(owner_id=child_id)
    db = MagicMock()

    with patch("app.utils.visibility.get_descendant_ids", return_value=[child_id]):
        assert can_user_view_task(task, current, db) is True


def test_can_user_view_task_still_allows_own_and_assigned():
    current = _user("Agent")
    db = MagicMock()
    own = _task(owner_id=current.id)
    assigned = _task(owner_id=uuid4(), assigned_id=current.id)

    assert can_user_view_task(own, current, db) is True
    assert can_user_view_task(assigned, current, db) is True


def test_can_user_view_task_denies_unrelated_task():
    current = _user("Head")
    task = _task(owner_id=uuid4(), assigned_id=uuid4())
    db = MagicMock()

    with patch("app.utils.visibility.get_descendant_ids", return_value=[]):
        assert can_user_view_task(task, current, db) is False


def test_admin_can_view_any_task():
    current = _user("Admin")
    task = _task(owner_id=uuid4())
    assert can_user_view_task(task, current, MagicMock()) is True


def _call_column_default(arg):
    """SQLAlchemy 2 wraps 0-arg defaults as ``lambda ctx: fn()``."""
    try:
        return arg()
    except TypeError:
        return arg(None)


def _assert_callable_now_default(model):
    default = model.__table__.c.created_at.default
    assert default is not None
    assert callable(default.arg)
    first = _call_column_default(default.arg)
    second = _call_column_default(default.arg)
    assert isinstance(first, datetime)
    assert first.tzinfo is not None
    assert first.tzinfo.utcoffset(first) == timezone.utc.utcoffset(first)
    assert second >= first


def test_notification_created_at_default_is_callable():
    _assert_callable_now_default(Notification)


def test_activity_log_created_at_default_is_callable():
    _assert_callable_now_default(ActivityLog)
