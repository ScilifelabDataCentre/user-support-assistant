"""Support API: the API the front end (the browser extension) talks to.

  POST /api/support/answer    answer the user's question
  POST /api/support/feedback  record a like (up) or dislike (down) for one answer

POST /api/support/answer takes the user's question as a string (and optionally the
ticket ID and the email ID from the ticketing system) and returns one JSON response
(no streaming):
  - request_id: the id of the saved request (a support_requests row); the front end
    sends it to POST /api/support/feedback. null if the request could not be saved;
  - answer: the full RAG-generated answer, followed by a "Sources:" list of the
    documentation sections (with their links) and history tickets (ticket ID, subject,
    subcategory) it uses, numbered 1..n;
  - sources: the metadata of those sections and tickets, each with its "number" in
    that list.

POST /api/support/feedback takes a request_id, a rating ("up", "down", or null for no
rating) and an optional comment, and saves them on that request's row; a re-submit for
the same request_id overwrites the earlier feedback, so null also takes a rating back.
404 if there is no such request.

The answer comes from the LLM chat service (ai_agents/llm_chat.py), which runs the
RAG graph built once at startup (see app.py). The endpoints are async, so one process
serves many questions at once: nothing they call may block (no sync network calls).
"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from ai_agents.llm_chat import llm_chat
from db.support_requests import save_feedback

router = APIRouter(prefix="/support", tags=["support"])


class AnswerRequest(BaseModel):
    """Request body of POST /api/support/answer."""

    question: str = Field(min_length=1, description="The user's question.")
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


class AnswerResponse(BaseModel):
    """Response of POST /api/support/answer."""

    request_id: int | None = Field(
        description="ID of this request; send it to POST /api/support/feedback. "
                    "null if the request could not be saved."
    )
    answer: str = Field(description='The full answer, followed by its "Sources:" list.')
    sources: list[Source] = Field(description="Metadata of the sections and tickets the answer uses.")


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


@router.post("/answer", response_model=AnswerResponse)
async def answer(body: AnswerRequest, request: Request):
    """Answer the user's question with the RAG-generated response and its sources;
    the request and its answer are saved in Postgres (support_requests table)."""
    rag_graph = request.app.state.rag_graph
    postgres_pool = request.app.state.postgres_pool
    request_id, answer_text, sources = await llm_chat(
        rag_graph, body.question, postgres_pool, body.ticket_id, body.email_id
    )
    return AnswerResponse(request_id=request_id, answer=answer_text, sources=sources)


@router.post("/feedback", response_model=FeedbackResponse)
async def feedback(body: FeedbackRequest, request: Request):
    """Save a like (up), dislike (down) or no rating (null), and an optional comment, for
    one answer; a re-submit overwrites the earlier feedback. 404 if there is no such request."""
    postgres_pool = request.app.state.postgres_pool
    saved = await save_feedback(postgres_pool, body.request_id, body.rating, body.comment)
    if saved is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No request with request_id {body.request_id}.")
    return FeedbackResponse(**saved)
