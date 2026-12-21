"""LLM chat service: what POST /api/support/answer calls to answer a question.

llm_chat_stream() runs the RAG graph (graph/rag_graph.py, built once at startup in
app.py) for one question and yields the answer as it is written, so the API does not
need to know the graph's state:

  1. ("token", text): a piece of the draft answer, while the LLM writes it (Step 5).
     The draft still has the LLM's [n] citations and no "Sources:" list. A blocked
     question has no tokens.
  2. ("done", {"request_id", "answer", "sources"}): once, at the end: the final answer
     (citations removed, "Sources:" list added, Step 6), which replaces the draft.

Before the "done" event, given the Postgres pool, it saves the request and what the
graph did with it as one row of the support_requests table (db/support_requests.py);
request_id is that row's id: the id the front end sends with its feedback. A request
stopped before the end (the client went away, or an error) is not saved.
"""

import logging
import time

from ai_agents.nodes.retrieve import CHUNK_METADATA_FIELDS
from db.support_requests import save_request

logger = logging.getLogger(__name__)

# The stream modes of the graph run: "custom" for the tokens the generate_answer
# node writes, "values" for the state after each node (the last one is the final state)
STREAM_MODES = ["custom", "values"]


def retrieved_chunks_record(final_state):
    """All chunks given to the LLM with the prompt, as stored in
    support_requests.retrieved_chunks: in prompt order (Serve docs first, then history
    tickets), each with its rank, source, score, the metadata fields of its source and
    a copy of its text; None if the question was blocked (nothing was retrieved)."""
    if final_state["blocked"]:
        return None
    records = []
    for chunk in final_state["chunks"]:
        record = {"rank": chunk["number"], "source": chunk["source"], "score": chunk["score"]}
        for field in CHUNK_METADATA_FIELDS[chunk["source"]]:
            record[field] = chunk[field]
        record["content"] = chunk["text"]
        records.append(record)
    return records


async def save_chat(postgres_pool, ticket_id, email_id, question, final_state):
    """Save the request and its answer as one support_requests row; return its id. A
    database error is logged, not raised, and gives None: the user still gets the
    answer, but cannot give feedback on it."""
    try:
        row_id = await save_request(
            postgres_pool,
            ticket_id=ticket_id,
            email_id=email_id,
            user_request=question,
            guardrail_blocked=final_state["blocked"],
            # TODO: set from the graph state once the query rewriter node exists
            rewritten_query=None,
            retrieved_chunks=retrieved_chunks_record(final_state),
            suggested_response=final_state["answer"],
        )
    except Exception:
        logger.exception("Could not save the request to Postgres")
        return None
    logger.info("Request saved as support_requests id %d", row_id)
    return row_id


async def llm_chat_stream(rag_graph, question, postgres_pool=None, ticket_id=None, email_id=None):
    """Answer one question with the RAG graph; yield ("token", text) for each piece of
    the draft answer, then ("done", {"request_id", "answer", "sources"}): the id of the
    saved support_requests row (None without postgres_pool, or if the save failed),
    the full answer followed by its "Sources:" list, and the metadata of the chunks it
    cites (empty when it cites none). An error in the graph is raised.
    Async: while it waits on the network, the process serves other questions."""
    start = time.perf_counter()
    final_state = None
    async for mode, chunk in rag_graph.astream({"question": question}, stream_mode=STREAM_MODES):
        if mode == "custom":
            yield "token", chunk["token"]
        elif mode == "values":
            final_state = chunk
    logger.info("Question answered in %.1fs", time.perf_counter() - start)

    request_id = None
    if postgres_pool is not None:
        request_id = await save_chat(postgres_pool, ticket_id, email_id, question, final_state)
    yield "done", {
        "request_id": request_id,
        "answer": final_state["answer"],
        "sources": final_state["sources"],
    }
