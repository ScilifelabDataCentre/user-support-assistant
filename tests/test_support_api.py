"""Tests for the support API (api/support.py): POST /api/support/answer streams the
draft answer and ends with the final answer and the request_id of the saved request,
and POST /api/support/feedback saves a like or dislike on it. No Postgres server or
LLM is used: FakePool stands in for the async connection pool and keeps the
support_requests rows in memory, and FakeRagGraph streams a fixed answer."""

import json
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import support
from db.support_requests import FEEDBACK_SQL, INSERT_SQL

ANSWER = "Use the Shiny app form. [1]\n\nSources:\n[1] Shiny app hosting: https://serve.scilifelab.se/docs/"
TOKENS = ["Use the Shiny", " app form. [1]"]
SOURCE = {"number": 1, "source": "serve_docs", "page_title": "Shiny app hosting"}


class FakeCursor:
    """The cursor execute() returns: fetchone() gives the row of the statement."""

    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row


class FakeConnection:
    """Runs INSERT_SQL and FEEDBACK_SQL on the pool's in-memory rows."""

    def __init__(self, pool):
        self.pool = pool

    async def execute(self, sql, values=None):
        if sql == INSERT_SQL:
            row_id = len(self.pool.rows) + 1
            columns = ["ticket_id", "email_id", "user_request", "guardrail_blocked", "rewritten_query",
                       "retrieved_chunks", "suggested_response"]
            row = {"id": row_id, "rating": None, "feedback_comment": None, "feedback_at": None}
            for column, value in zip(columns, values):
                row[column] = value
            self.pool.rows[row_id] = row
            return FakeCursor((row_id,))
        if sql == FEEDBACK_SQL:
            rating, comment, request_id = values
            row = self.pool.rows.get(request_id)
            if row is None:
                return FakeCursor(None)
            row["rating"] = rating
            row["feedback_comment"] = comment
            row["feedback_at"] = datetime.now(timezone.utc)
            return FakeCursor((row["id"], row["rating"], row["feedback_comment"], row["feedback_at"]))
        raise AssertionError(f"Unexpected SQL: {sql}")


class FakeConnectionContext:
    """What pool.connection() returns: an async context manager giving a connection."""

    def __init__(self, pool):
        self.pool = pool

    async def __aenter__(self):
        return FakeConnection(self.pool)

    async def __aexit__(self, *exc):
        return False


class FakePool:
    """The AsyncConnectionPool methods db/support_requests.py calls, in memory."""

    def __init__(self):
        # support_requests rows by id
        self.rows = {}

    def connection(self):
        return FakeConnectionContext(self)


class FakeRagGraph:
    """The compiled RAG graph: astream() streams fixed tokens ("custom" mode), then
    the final state ("values" mode)."""

    async def astream(self, state, stream_mode):
        assert stream_mode == ["custom", "values"]
        yield "values", {"question": state["question"]}
        for token in TOKENS:
            yield "custom", {"token": token}
        yield "values", {"blocked": False, "chunks": [], "answer": ANSWER, "sources": [SOURCE]}


class FailingRagGraph:
    """A RAG graph that fails after the first token, e.g. the LLM connection breaks."""

    async def astream(self, state, stream_mode):
        yield "custom", {"token": TOKENS[0]}
        raise RuntimeError("LLM unavailable")


def sse_events(response):
    """The (event, data) pairs of a text/event-stream response, data parsed as JSON;
    ": ping" comments are skipped."""
    events = []
    for block in response.text.split("\n\n"):
        event = None
        data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[len("event: "):]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: "):])
        if event is not None:
            events.append((event, data))
    return events


def done_data(response):
    """The data of the "done" event of an answer response."""
    events = sse_events(response)
    assert events[-1][0] == "done"
    return events[-1][1]


@pytest.fixture
def pool():
    return FakePool()


@pytest.fixture
def client(pool):
    app = FastAPI()
    app.state.rag_graph = FakeRagGraph()
    app.state.postgres_pool = pool
    app.include_router(support.router, prefix="/api")
    return TestClient(app)


def test_answer_streams_tokens_then_done(client):
    response = client.post("/api/support/answer", json={"question": "How do I deploy a Shiny app?"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = sse_events(response)
    expected = [
        ("token", {"text": TOKENS[0]}),
        ("token", {"text": TOKENS[1]}),
        ("done", {"request_id": 1, "answer": ANSWER, "sources": events[-1][1]["sources"]}),
    ]
    assert events == expected


def test_answer_returns_request_id_and_saves_ids(client, pool):
    body = {"question": "How do I deploy a Shiny app?", "ticket_id": "KTH-INC-1", "email_id": "A"}
    response = client.post("/api/support/answer", json=body)
    assert response.status_code == 200
    data = done_data(response)
    assert data["request_id"] == 1
    assert data["answer"] == ANSWER
    assert data["sources"][0]["page_title"] == "Shiny app hosting"
    row = pool.rows[1]
    assert row["ticket_id"] == "KTH-INC-1"
    assert row["email_id"] == "A"
    assert row["user_request"] == "How do I deploy a Shiny app?"
    assert row["suggested_response"] == ANSWER


def test_answer_error_is_an_error_event_and_not_saved(pool):
    app = FastAPI()
    app.state.rag_graph = FailingRagGraph()
    app.state.postgres_pool = pool
    app.include_router(support.router, prefix="/api")
    response = TestClient(app).post("/api/support/answer", json={"question": "Hi"})
    assert response.status_code == 200
    events = sse_events(response)
    assert events == [("token", {"text": TOKENS[0]}), ("error", {"message": support.ANSWER_ERROR})]
    assert pool.rows == {}


def test_answer_empty_question_is_422(client):
    response = client.post("/api/support/answer", json={"question": ""})
    assert response.status_code == 422


def test_answer_question_at_the_length_limit_is_answered(client):
    question = "x" * support.MAX_QUESTION_LENGTH
    response = client.post("/api/support/answer", json={"question": question})
    assert response.status_code == 200
    assert done_data(response)["answer"] == ANSWER


def test_answer_too_long_question_is_422_and_not_saved(client, pool):
    question = "x" * (support.MAX_QUESTION_LENGTH + 1)
    response = client.post("/api/support/answer", json={"question": question})
    assert response.status_code == 422
    assert response.json()["detail"][0]["msg"] == "String should have at most 15000 characters"
    assert pool.rows == {}


def test_old_user_support_path_is_gone(client):
    response = client.post("/api/user-support", json={"question": "Hi"})
    assert response.status_code == 404


def test_feedback_is_saved(client, pool):
    client.post("/api/support/answer", json={"question": "How do I deploy a Shiny app?"})
    response = client.post("/api/support/feedback", json={"request_id": 1, "rating": "up"})
    assert response.status_code == 200
    data = response.json()
    assert data["request_id"] == 1
    assert data["rating"] == "up"
    assert data["comment"] is None
    assert data["feedback_at"] is not None
    assert pool.rows[1]["rating"] == "up"


def test_feedback_resubmit_overwrites(client, pool):
    client.post("/api/support/answer", json={"question": "How do I deploy a Shiny app?"})
    client.post("/api/support/feedback", json={"request_id": 1, "rating": "up", "comment": "Good"})
    response = client.post("/api/support/feedback", json={"request_id": 1, "rating": "down"})
    assert response.status_code == 200
    assert pool.rows[1]["rating"] == "down"
    assert pool.rows[1]["feedback_comment"] is None


def test_feedback_comment_without_rating_is_saved(client, pool):
    client.post("/api/support/answer", json={"question": "How do I deploy a Shiny app?"})
    body = {"request_id": 1, "rating": None, "comment": "Wrong link"}
    response = client.post("/api/support/feedback", json=body)
    assert response.status_code == 200
    assert response.json()["rating"] is None
    assert pool.rows[1]["rating"] is None
    assert pool.rows[1]["feedback_comment"] == "Wrong link"


def test_feedback_null_rating_takes_the_rating_back(client, pool):
    client.post("/api/support/answer", json={"question": "How do I deploy a Shiny app?"})
    client.post("/api/support/feedback", json={"request_id": 1, "rating": "up", "comment": "Good"})
    body = {"request_id": 1, "rating": None, "comment": "Good"}
    response = client.post("/api/support/feedback", json=body)
    assert response.status_code == 200
    assert pool.rows[1]["rating"] is None
    assert pool.rows[1]["feedback_comment"] == "Good"


def test_feedback_without_rating_field_is_422(client, pool):
    client.post("/api/support/answer", json={"question": "How do I deploy a Shiny app?"})
    client.post("/api/support/feedback", json={"request_id": 1, "rating": "up"})
    response = client.post("/api/support/feedback", json={"request_id": 1, "comment": "Good"})
    assert response.status_code == 422
    assert pool.rows[1]["rating"] == "up"


def test_feedback_unknown_request_is_404(client):
    response = client.post("/api/support/feedback", json={"request_id": 999, "rating": "up"})
    assert response.status_code == 404


@pytest.mark.parametrize("rating", ["like", "UP", ""])
def test_feedback_invalid_rating_is_422(client, rating):
    client.post("/api/support/answer", json={"question": "How do I deploy a Shiny app?"})
    response = client.post("/api/support/feedback", json={"request_id": 1, "rating": rating})
    assert response.status_code == 422


def test_answer_without_saved_request_has_null_request_id():
    class BrokenPool:
        def connection(self):
            raise RuntimeError("database down")

    app = FastAPI()
    app.state.rag_graph = FakeRagGraph()
    app.state.postgres_pool = BrokenPool()
    app.include_router(support.router, prefix="/api")
    response = TestClient(app).post("/api/support/answer", json={"question": "Hi"})
    assert response.status_code == 200
    data = done_data(response)
    assert data["request_id"] is None
    assert data["answer"] == ANSWER
