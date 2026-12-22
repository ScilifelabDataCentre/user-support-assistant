"""support_requests table: one row per question to POST /api/support/answer.

  Step 1. Create the table: run schema.sql at startup (see app.py); it only creates
          what does not exist yet, so existing rows are kept.
  Step 2. Save a request: insert one row with the question, what the RAG graph did
          with it and the suggested response (called by ai_agents/llm_chat.py).
  Step 3. Save feedback: set the rating, the comment and the feedback time on one
          request's row (called by POST /api/support/feedback); a re-submit
          overwrites the earlier feedback.

Every function takes the app's async connection pool (core/clients.py postgres_pool)
and is async, so a slow database never blocks the other requests.
"""

from pathlib import Path

from psycopg.types.json import Jsonb

SCHEMA_FILE = Path(__file__).with_name("schema.sql")

INSERT_SQL = """
    INSERT INTO support_requests
        (ticket_id, email_id, user_request, guardrail_blocked, rewritten_query, retrieved_chunks,
         suggested_response)
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    RETURNING id
"""

FEEDBACK_SQL = """
    UPDATE support_requests
    SET rating = %s, feedback_comment = %s, feedback_at = now()
    WHERE id = %s
    RETURNING id, rating, feedback_comment, feedback_at
"""


# ---------------------------- Step 1: create the table -----------------------

async def create_table(pool):
    """Step 1: create the tables and indexes in schema.sql that do not exist yet."""
    schema = SCHEMA_FILE.read_text(encoding="utf-8")
    # Leaving the block commits the transaction
    async with pool.connection() as conn:
        await conn.execute(schema)


# ---------------------------- Step 2: save a request -------------------------

async def save_request(pool, ticket_id, email_id, user_request, guardrail_blocked, rewritten_query,
                       retrieved_chunks, suggested_response):
    """Step 2: insert one request; return the new row's id. retrieved_chunks is a list
    of dicts (stored as JSONB), or None if the question was blocked."""
    chunks_json = None
    if retrieved_chunks is not None:
        chunks_json = Jsonb(retrieved_chunks)
    values = (ticket_id, email_id, user_request, guardrail_blocked, rewritten_query, chunks_json,
              suggested_response)
    async with pool.connection() as conn:
        cur = await conn.execute(INSERT_SQL, values)
        row = await cur.fetchone()
    return row[0]


# ---------------------------- Step 3: save feedback --------------------------

async def save_feedback(pool, request_id, rating, comment):
    """Step 3: save the rating ("up", "down" or None) and comment (or None) on request
    request_id, overwriting earlier feedback; return the feedback as saved
    ({request_id, rating, comment, feedback_at}), or None if there is no such request."""
    async with pool.connection() as conn:
        cur = await conn.execute(FEEDBACK_SQL, (rating, comment, request_id))
        row = await cur.fetchone()
    if row is None:
        return None
    saved = {
        "request_id": row[0],
        "rating": row[1],
        "comment": row[2],
        "feedback_at": row[3],
    }
    return saved
