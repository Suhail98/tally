"""Integration tests against a real PostgreSQL.

Skipped unless TEST_DATABASE_URL is set, for example:
    TEST_DATABASE_URL=postgresql://tally:tally@127.0.0.1:5432/tally_test pytest
The tests create and delete their own polls; point them at a throwaway database.
"""

import os
import uuid

import pytest

from conftest import ADMIN, build_client

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set (integration tests need PostgreSQL)")


@pytest.fixture
def pg_client():
    from app.store import PostgresStore

    store = PostgresStore(URL)
    with build_client(store=store) as c:
        yield c


def test_healthz_sees_postgres(pg_client):
    assert pg_client.get("/api/healthz").json() == {"status": "ok", "store": "postgres", "db": "up"}


def test_full_poll_lifecycle(pg_client):
    question = f"Integration {uuid.uuid4().hex[:8]}?"
    r = pg_client.post("/api/polls", json={"question": question, "options": ["red", "blue"]}, headers=ADMIN)
    assert r.status_code == 201
    poll = r.json()
    red, blue = (o["id"] for o in poll["options"])
    url = f"/api/polls/{poll['id']}/votes"

    assert pg_client.post(url, json={"option_id": red, "voter_id": "pg-browser-1"}).status_code == 201
    assert pg_client.post(url, json={"option_id": blue, "voter_id": "pg-browser-1"}).status_code == 409
    assert pg_client.post(url, json={"option_id": blue, "voter_id": "pg-browser-2"}).status_code == 201

    got = pg_client.get(f"/api/polls/{poll['id']}").json()
    assert [o["votes"] for o in got["options"]] == [1, 1] and got["total_votes"] == 2
    assert question in [p["question"] for p in pg_client.get("/api/polls").json()]

    assert pg_client.post(f"/api/polls/{poll['id']}/close", headers=ADMIN).json()["closed"] is True
    assert pg_client.post(url, json={"option_id": red, "voter_id": "pg-browser-3"}).status_code == 409
    assert pg_client.delete(f"/api/polls/{poll['id']}", headers=ADMIN).status_code == 204
    assert pg_client.get(f"/api/polls/{poll['id']}").status_code == 404


def test_stats_include_the_server_version(pg_client):
    body = pg_client.get("/api/admin/stats", headers=ADMIN).json()
    assert body["store"] == "postgres" and body["postgres"]
