"""GET /tasks deadline and team filters (isolated in-memory SQLite)."""
from datetime import date
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import DefaultClause, MetaData, create_engine, event, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api import tasks as tasks_api
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.company import Company
from app.models.task import Task
from app.models.team import Team
from app.models.user import User


@pytest.fixture
def context(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def setup_sqlite(connection, _):
        connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
        connection.execute("PRAGMA foreign_keys=ON")

    metadata = MetaData()
    for model in (User, Company, Team, Task):
        table = model.__table__.to_metadata(metadata)
        for column in table.columns:
            if column.server_default is not None:
                default = str(column.server_default.arg)
                if default == "gen_random_uuid()":
                    column.server_default = DefaultClause(text("(gen_random_uuid())"))
                elif default == "NOW()":
                    column.server_default = DefaultClause(text("CURRENT_TIMESTAMP"))
    metadata.create_all(engine)

    with Session(engine, expire_on_commit=False) as db:
        actor = User(
            id=uuid4(),
            email="actor@test.local",
            username="actor",
            first_name="Test",
            last_name="Actor",
            hashed_password="unused",
            user_type="Admin",
            is_active=True,
        )
        company = Company(id=uuid4(), name="Filter Co")
        db.add_all([actor, company])
        db.flush()
        team = Team(
            id=uuid4(),
            name="Filter Team",
            head_user_id=actor.id,
            created_by_user_id=actor.id,
        )
        db.add(team)
        db.flush()

        early = Task(
            id=uuid4(),
            title="Early",
            company_id=company.id,
            department="Ops",
            urgency_label="Urgent",
            start_date=date(2026, 1, 1),
            deadline=date(2026, 1, 10),
            owner_user_id=actor.id,
            assigned_user_id=actor.id,
            status="New",
        )
        late = Task(
            id=uuid4(),
            title="Late",
            company_id=company.id,
            department="Ops",
            urgency_label="Urgent",
            start_date=date(2026, 1, 1),
            deadline=date(2026, 3, 15),
            owner_user_id=actor.id,
            assigned_user_id=actor.id,
            status="New",
        )
        team_task = Task(
            id=uuid4(),
            title="Team task",
            company_id=company.id,
            department="Ops",
            urgency_label="Important",
            start_date=date(2026, 1, 1),
            deadline=date(2026, 2, 1),
            owner_user_id=actor.id,
            assigned_team_id=team.id,
            status="New",
        )
        db.add_all([early, late, team_task])
        db.commit()

        monkeypatch.setattr(tasks_api, "log_activity", lambda **_data: None)
        app = FastAPI()
        app.include_router(tasks_api.router)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: actor
        with TestClient(app) as client:
            yield client, early, late, team_task, team
    engine.dispose()


def _titles(response):
    assert response.status_code == 200, response.text
    return {item["title"] for item in response.json()["tasks"]}


def test_deadline_from_to_filters_inclusive_range(context):
    client, early, late, team_task, _team = context
    assert _titles(client.get("/tasks", params={"deadline_from": "2026-01-01", "deadline_to": "2026-01-31"})) == {
        early.title
    }
    assert _titles(client.get("/tasks", params={"deadline_from": "2026-02-01", "deadline_to": "2026-03-31"})) == {
        late.title,
        team_task.title,
    }


def test_deadline_from_after_to_is_400(context):
    client = context[0]
    response = client.get("/tasks", params={"deadline_from": "2026-03-01", "deadline_to": "2026-01-01"})
    assert response.status_code == 400
    assert "deadline_from" in response.json()["detail"]


def test_team_filter_returns_only_that_team(context):
    client, _early, _late, team_task, team = context
    titles = _titles(client.get("/tasks", params={"team_filter": str(team.id)}))
    assert titles == {team_task.title}
