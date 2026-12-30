"""Support API: the API the front end (the browser extension) talks to.

  POST /api/support/answer      answer the user's question
  POST /api/support/feedback    record a like (up) or dislike (down) for one answer
  GET  /api/support/auth-check  is the API key right? (the front end's "Test connection")

POST /api/support/answer takes the user's question as a string (and optionally the
ticket ID and the email ID from the ticketing system) and streams the answer as
Server-Sent Events (text/event-stream), each with a JSON "data":
  1. "token" events, {"text": "..."}: the draft answer, piece by piece, as the LLM
     writes it. The draft has the LLM's [n] citations and no "Sources:" list. A
     question blocked as prompt injection has none;
  2. one "done" event (AnswerResponse), last:
     - request_id: the id of the saved request (a support_requests row); the front
       end sends it to POST /api/support/feedback. null if the request could not be
       saved;
     - answer: the full RAG-generated answer, which replaces the draft: its citations
       removed and followed by a "Sources:" list of the documentation sections (with
       their links) and history tickets (ticket ID, subject, subcategory) it uses,
       numbered 1..n;
     - sources: the metadata of those sections and tickets, each with its "number" in
       that list.
  Or, instead of "done", one "error" event, {"message": "..."}, if answering failed
  (e.g. the LLM or Qdrant is unavailable): the stream has started with status 200, so
  the error cannot be an HTTP status. An invalid body (e.g. an empty question, or one
  longer than MAX_QUESTION_LENGTH characters) is still a 422, before the stream.
FastAPI also sends a ": ping" comment every 15 s while nothing else is sent (e.g. while
the chunks are retrieved), and the headers that keep proxies from buffering the stream.

POST /api/support/feedback takes a request_id, a rating ("up", "down", or null for no
rating) and an optional comment, and saves them on that request's row; a re-submit for
the same request_id overwrites the earlier feedback, so null also takes a rating back.
404 if there is no such request.

GET /api/support/auth-check does nothing but answer 204 No Content: like every
/api/support endpoint it needs SERVICE_API_KEY (see app.py), so a wrong or missing key
gets 401. The front end calls it to test the key the user entered, without asking the
LLM or saving anything; GET /health cannot test the key, as it needs none.

The answer comes from the LLM chat service (ai_agents/llm_chat.py), which runs the
RAG graph built once at startup (see app.py). The endpoints are async, so one process
serves many questions at once: nothing they call may block (no sync network calls).
"""

import asyncio
import logging
from collections.abc import AsyncIterable
from contextlib import aclosing
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field

from ai_agents.llm_chat import llm_chat_stream
from db.support_requests import save_feedback

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/support", tags=["support"])

# The message of the "error" event; the cause is in the server log, not sent to the user
ANSWER_ERROR = "The assistant could not answer. Please try again."
# Longest question accepted (characters); longer gets a 422. The question is embedded
# whole by EMBEDDING_MODEL (bge-m3: at most 8192 tokens, a longer input is an error).
# Measured: English ~3.7 characters per token, Swedish ~4.4, logs and URLs ~2.4, so
# 15,000 characters of logs are ~6,300 tokens. The front end has the same limit
# (MAX_QUESTION_LENGTH in src/lib/constants.ts of user-support-assistant-frontend)
MAX_QUESTION_LENGTH = 15_000


class AnswerRequest(BaseModel):
    """Request body of POST /api/support/answer."""

    question: str = Field(
        min_length=1,
        max_length=MAX_QUESTION_LENGTH,
        description=f"The user's question, at most {MAX_QUESTION_LENGTH:,} characters.",
    )
    ticket_id: str | None = Field(default=None, description="Ticket ID from the ticketing system, if any.")
    email_id: str | None = Field(default=None, description="ID of the customer email within the ticket, if any.")


class Source(BaseModel):
    """A documentation section or a history ticket the answer uses. "source" says
    which; the fields of the other kind are null."""

    number: int = Field(description='Its number in the "Sources:" list, 1..n.')
    source: str = Field(description='"serve_docs" for a documentation section, "history_tickets" for a ticket.')

    # A documentation section (source "serve_docs")
    page_title: str | None = Field(default=None, description="Title of the docs page.")
    headings: list[str] | None = Field(default=None, description="Heading path of the section within the page.")
    section_url: str | None = Field(default=None, description="Link to the section on the SciLifeLab Serve site.")
    source_url: str | None = Field(default=None, description="Link to the whole docs page.")
    type: str | None = Field(default=None, description='"section", or "faq" for an FAQ question + answer.')

    # A history ticket (source "history_tickets")
    incident_id: str | None = Field(default=None, description="ID of the ticket.")
    subcategory: str | None = Field(default=None, description="Subcategory of the ticket, if it has one.")
    subject: str | None = Field(default=None, description="Subject of the ticket.")


class TokenEvent(BaseModel):
    """Data of a "token" event of POST /api/support/answer."""

    text: str = Field(description="The next piece of the draft answer.")


class AnswerResponse(BaseModel):
    """Data of the "done" event of POST /api/support/answer: the final answer."""

    request_id: int | None = Field(
        description="ID of this request; send it to POST /api/support/feedback. "
                    "null if the request could not be saved."
    )
    answer: str = Field(description='The full answer, followed by its "Sources:" list.')
    sources: list[Source] = Field(description="Metadata of the sections and tickets the answer uses.")


class ErrorEvent(BaseModel):
    """Data of the "error" event of POST /api/support/answer."""

    message: str = Field(description="What went wrong, for the user.")


class FeedbackRequest(BaseModel):
    """Request body of POST /api/support/feedback."""

    request_id: int = Field(description="The request_id returned by POST /api/support/answer.")
    # No default: a caller that forgets the rating gets a 422, rather than clear a saved one
    rating: Literal["up", "down"] | None = Field(
        description='"up" (like), "down" (dislike), or null: no rating (a comment only, or the rating taken back).'
    )
    comment: str | None = Field(default=None, description="Optional comment from staff.")


class FeedbackResponse(BaseModel):
    """Response of POST /api/support/feedback: the feedback as saved."""

    request_id: int
    rating: Literal["up", "down"] | None
    comment: str | None
    feedback_at: datetime


@router.post("/answer", response_class=EventSourceResponse)
async def answer(body: AnswerRequest, request: Request) -> AsyncIterable[ServerSentEvent]:
    """Answer the user's question, streamed as Server-Sent Events: "token" events
    ({"text"}) with the draft answer, then one "done" event ({"request_id", "answer",
    "sources"}) with the final answer and its sources, or one "error" event
    ({"message"}) if answering failed. The request and its answer are saved in
    Postgres (support_requests table) before the "done" event."""
    rag_graph = request.app.state.rag_graph
    postgres_pool = request.app.state.postgres_pool
    events = llm_chat_stream(rag_graph, body.question, postgres_pool, body.ticket_id, body.email_id)
    try:
        # aclosing: if the client goes away (e.g. the user stops the answer), the graph
        # run and its LLM request are closed at once, not when garbage collected
        async with aclosing(events):
            async for event, data in events:
                if event == "token":
                    yield ServerSentEvent(event="token", data=TokenEvent(text=data))
                elif event == "done":
                    yield ServerSentEvent(event="done", data=AnswerResponse(**data))
    except asyncio.CancelledError:
        # The client went away: nothing more can be sent, and the request is not saved
        logger.info("Client disconnected: answer stopped")
        raise
    except Exception:
        logger.exception("Could not answer the question")
        yield ServerSentEvent(event="error", data=ErrorEvent(message=ANSWER_ERROR))


@router.post("/feedback", response_model=FeedbackResponse)
async def feedback(body: FeedbackRequest, request: Request):
    """Save a like (up), dislike (down) or no rating (null), and an optional comment, for
    one answer; a re-submit overwrites the earlier feedback. 404 if there is no such request."""
    postgres_pool = request.app.state.postgres_pool
    saved = await save_feedback(postgres_pool, body.request_id, body.rating, body.comment)
    if saved is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No request with request_id {body.request_id}.")
    return FeedbackResponse(**saved)


@router.get("/auth-check", status_code=status.HTTP_204_NO_CONTENT)
async def auth_check():
    """Answer 204 No Content if the request sent the right API key (401 if not, from
    the key check of the /api/support endpoints): the front end's "Test connection"."""
