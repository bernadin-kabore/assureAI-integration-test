"""Writes must be committed before the client receives a success response."""

from fastapi.testclient import TestClient

import app.db as app_db
from app.main import app


def test_commit_happens_before_response_is_sent(db, monkeypatch):
    events: list[str] = []
    real_factory = app_db.SessionLocal

    def recording_factory():
        session = real_factory()
        real_commit = session.commit

        def commit():
            real_commit()
            events.append("commit")

        session.commit = commit
        return session

    async def recording_app(scope, receive, send):
        async def tracked_send(message):
            if message["type"] == "http.response.start":
                events.append("response")
            await send(message)

        await app(scope, receive, tracked_send)

    monkeypatch.setattr(app_db, "SessionLocal", recording_factory)
    with TestClient(recording_app) as client:
        resp = client.post("/api/auth/register", json={"email": "order@example.test", "password": "pw-123456"})
    assert resp.status_code == 201
    assert events.index("commit") < events.index("response"), events
