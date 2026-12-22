-- Tables of the Postgres database (POSTGRES_DB in .env).
-- Run at every startup by db/support_requests.py create_table(), so each statement
-- must be safe to run again (IF NOT EXISTS).

-- One row per question to POST /api/support/answer (one row = one request_id): the
-- request, what the RAG graph did with it, the suggested response and the staff's
-- feedback on it. A ticket has one or more customer emails, and each email one or
-- more requests; tickets and emails have no table of their own.
CREATE TABLE IF NOT EXISTS support_requests (
    -- The request_id, returned by POST /api/support/answer and sent back with feedback
    id                 BIGSERIAL PRIMARY KEY,
    -- Ticket ID from the ticketing system (NULL if the caller sent none)
    ticket_id          TEXT,
    -- Customer email within the ticket (NULL if the caller sent none)
    email_id           TEXT,
    -- Email text as sent, possibly edited by staff
    user_request       TEXT NOT NULL,
    -- true if the guard blocked the question
    guardrail_blocked  BOOLEAN NOT NULL,
    -- Query after rewriting (NULL if blocked, or while there is no rewriter)
    rewritten_query    TEXT,
    -- All chunks given to the LLM with the prompt, in prompt order (Serve docs first,
    -- then history tickets): an array of {rank, source, score, ..., content}, where
    -- ... is page_title, headings, section_url, source_url, type for a chunk with
    -- source "serve_docs", and incident_id, subcategory, subject for one with source
    -- "history_tickets" (NULL if blocked). Rows saved before the history tickets were
    -- added have no source: all their chunks are Serve docs chunks. A copy of the
    -- text, not Qdrant ids: a redeploy rebuilds the collection.
    retrieved_chunks   JSONB,
    -- Generated response, or the refusal if blocked
    suggested_response TEXT NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Feedback from POST /api/support/feedback; a re-submit overwrites all three.
    -- 'up' (like) or 'down' (dislike); NULL if not rated, or if the rating was taken back
    rating             TEXT CHECK (rating IN ('up', 'down')),
    -- Optional comment from staff
    feedback_comment   TEXT,
    -- Time of the latest feedback, or of taking it back
    feedback_at        TIMESTAMPTZ
);

-- Add the columns that tables created before them do not have yet
ALTER TABLE support_requests ADD COLUMN IF NOT EXISTS email_id TEXT;
ALTER TABLE support_requests ADD COLUMN IF NOT EXISTS rating TEXT CHECK (rating IN ('up', 'down'));
ALTER TABLE support_requests ADD COLUMN IF NOT EXISTS feedback_comment TEXT;
ALTER TABLE support_requests ADD COLUMN IF NOT EXISTS feedback_at TIMESTAMPTZ;

-- Find the requests of one ticket, or of one email in it, in time order
CREATE INDEX IF NOT EXISTS support_requests_ticket_email_created_idx
    ON support_requests (ticket_id, email_id, created_at);
-- Replaced by the index above, which also finds the requests of one ticket
DROP INDEX IF EXISTS support_requests_ticket_id_idx;
