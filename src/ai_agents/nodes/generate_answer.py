"""generate_answer node of the RAG graph: Steps 4-6 (see the steps in
graph/rag_graph.py).

One function per step, then the node that runs them in order. The node takes the
RagState (state.py) and returns the keys it adds; it also takes the async API client
and the semaphore it needs, which graph/rag_graph.py binds when it adds the node.
Step 5 is async (it waits on the network); Steps 4 and 6 only compute.

Step 5 streams the answer from the LLM: each piece of it goes to the graph's stream
writer as {"token": text} while the model writes,
so the API can send the draft answer to the user before Step 6 runs (see llm_chat.py).
When the graph is run without the "custom" stream mode, the writer does nothing.
"""

import logging
import re
import time

from langgraph.config import get_stream_writer

from ai_agents.prompts.generate_answer_prompt import (
    CHUNK_SEPARATOR,
    NO_CHUNKS,
    SERVE_DOCS_CHUNK_TEMPLATE,
    SERVE_DOCS_SOURCE_LINE_TEMPLATE,
    SOURCES_HEADER,
    SYSTEM_PROMPT,
    TICKET_CHUNK_TEMPLATE,
    TICKET_SOURCE_LINE_TEMPLATE,
    USER_PROMPT_TEMPLATE,
)
from ai_agents.nodes.retrieve import CHUNK_METADATA_FIELDS, SERVE_DOCS
from core import config

logger = logging.getLogger(__name__)

# Retries of a failed LLM request; the openai client waits between them with
# exponential backoff. Few, because the user is waiting.
MAX_RETRIES = 2
# Seconds before an LLM request is given up
LLM_TIMEOUT = 120.0
# Low temperature: answers stay close to the chunks
TEMPERATURE = 0.2
# A citation in the answer, with the spaces before it: " [1]", or several numbers in
# one bracket like " [1, 3]". Not right after a letter or digit, so code like x[1] is
# not a citation
CITATION_RE = re.compile(r"[ \t]*(?<!\w)\[(\d+(?:\s*,\s*\d+)*)\]")


# ---------------------------- Step 4: build prompt ---------------------------

def format_chunk(chunk):
    """Step 4: one chunk as it is written in the user message: its number and title
    (a Serve docs chunk also its link), then its text."""
    if chunk["source"] == SERVE_DOCS:
        return SERVE_DOCS_CHUNK_TEMPLATE.format(
            number=chunk["number"],
            title=chunk["title"],
            url=chunk["section_url"],
            text=chunk["text"],
        )
    return TICKET_CHUNK_TEMPLATE.format(
        number=chunk["number"],
        title=chunk["title"],
        text=chunk["text"],
    )


def join_chunks(chunk_texts):
    """Step 4: the chunks of one section of the user message, or NO_CHUNKS if the
    section has none."""
    if not chunk_texts:
        return NO_CHUNKS
    return CHUNK_SEPARATOR.join(chunk_texts)


def build_prompt(question, chunks):
    """Step 4: the chat messages: the system prompt, then the numbered chunks (the
    Serve docs chunks and the history tickets in separate sections) and the question."""
    serve_docs_texts = []
    ticket_texts = []
    for chunk in chunks:
        chunk_text = format_chunk(chunk)
        if chunk["source"] == SERVE_DOCS:
            serve_docs_texts.append(chunk_text)
        else:
            ticket_texts.append(chunk_text)

    user_prompt = USER_PROMPT_TEMPLATE.format(
        serve_docs_chunks=join_chunks(serve_docs_texts),
        ticket_chunks=join_chunks(ticket_texts),
        question=question,
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    return messages


# ----------------------------- Step 5: call the LLM --------------------------

async def call_llm(messages, openai_client, openllm_semaphore, on_token=None):
    """Step 5: ask LLM_MODEL for the answer, streamed; call on_token(text) with each
    piece as it arrives. Return the full answer."""
    client = openai_client.with_options(max_retries=MAX_RETRIES, timeout=LLM_TIMEOUT)
    content_parts = []
    async with openllm_semaphore:
        start = time.perf_counter()
        first_token_seconds = None
        stream = await client.chat.completions.create(
            model=config.LLM_MODEL,
            messages=messages,
            temperature=TEMPERATURE,
            stream=True,
            # Thinking on or off (LLM_ENABLE_THINKING), through the model's chat
            # template (Qwen3 on vLLM). When on, the OpenLLM server sends the reasoning
            # in a separate field (reasoning_content), not in the content read here
            extra_body={"chat_template_kwargs": {"enable_thinking": config.LLM_ENABLE_THINKING}},
        )
        async for chunk in stream:
            # A chunk may have no choices (e.g. a usage-only chunk) or no content
            # (e.g. only the role, or reasoning in a separate field)
            if not chunk.choices:
                continue
            text = chunk.choices[0].delta.content
            if not text:
                continue
            content_parts.append(text)
            if first_token_seconds is None:
                first_token_seconds = time.perf_counter() - start
            if on_token is not None:
                on_token(text)
        elapsed = time.perf_counter() - start
    answer = "".join(content_parts).strip()
    if first_token_seconds is None:
        logger.info("LLM answered in %.1fs (%d chars)", elapsed, len(answer))
    else:
        logger.info("LLM answered in %.1fs, first text after %.1fs (%d chars)",
                    elapsed, first_token_seconds, len(answer))
    return answer


# ----------------------------- Step 6: add sources ---------------------------

def cited_numbers(answer):
    """Step 6: the chunk numbers the answer cites, e.g. {1, 3} for "... [1] ... [1, 3]"."""
    numbers = set()
    for match in CITATION_RE.finditer(answer):
        for number in match.group(1).split(","):
            numbers.add(int(number))
    return numbers


def remove_citations(answer):
    """Step 6: the answer without its [n] citations; the user sees only the "Sources:"
    list."""
    return CITATION_RE.sub("", answer)


def format_source_line(chunk, number):
    """Step 6: one line of the "Sources:" list: the source's new number and the
    chunk's title; a Serve docs chunk also its link. A history ticket has no link:
    its title names the ticket ID, subject and subcategory."""
    if chunk["source"] == SERVE_DOCS:
        return SERVE_DOCS_SOURCE_LINE_TEMPLATE.format(
            number=number,
            title=chunk["title"],
            url=chunk["section_url"],
        )
    return TICKET_SOURCE_LINE_TEMPLATE.format(number=number, title=chunk["title"])


def add_sources(answer, chunks):
    """Step 6: keep the chunks the answer cites as its sources (metadata only),
    renumbered 1..n in chunk order (Serve docs first, then history tickets); remove
    the [n] citations from the answer and append the sources to it as a "Sources:"
    list; return (answer, sources). Nothing cited: no sources, no "Sources:" list."""
    cited = cited_numbers(answer)
    logger.info("Answer cites chunks %s", sorted(cited))
    answer = remove_citations(answer)

    sources = []
    source_lines = []
    for chunk in chunks:
        if chunk["number"] not in cited:
            continue
        number = len(sources) + 1
        source = {"number": number, "source": chunk["source"]}
        for field in CHUNK_METADATA_FIELDS[chunk["source"]]:
            source[field] = chunk[field]
        sources.append(source)
        source_lines.append(format_source_line(chunk, number))
        if chunk["source"] == SERVE_DOCS:
            headings = " > ".join(chunk["headings"])
            logger.info("Source [%d] = chunk [%d]: Serve docs: %s | %s", number, chunk["number"],
                        chunk["page_title"], headings)
        else:
            logger.info("Source [%d] = chunk [%d]: Ticket: %s", number, chunk["number"],
                        chunk["incident_id"])

    if not sources:
        logger.warning("Answer cites no chunks: no sources")
        return answer, sources
    answer = answer + "\n\n" + SOURCES_HEADER + "\n" + "\n".join(source_lines)
    return answer, sources


# ------------------------------------ Node -----------------------------------

async def generate_answer(state, openai_client, openllm_semaphore):
    """Node: Steps 4-6, answer the question from the chunks, with its sources."""
    # Step 4. Build the prompt
    logger.info("Step 4: build the prompt (%d chunks)", len(state["chunks"]))
    messages = build_prompt(state["question"], state["chunks"])
    if config.SHOW_PROMPT:
        for message in messages:
            logger.info("Prompt (%s):\n%s", message["role"], message["content"])

    # Step 5. Call the LLM; each piece of the answer goes to the graph's stream as it
    # arrives (a no-op unless the graph runs with the "custom" stream mode)
    logger.info("Step 5: call the LLM (%s)", config.LLM_MODEL)
    writer = get_stream_writer()

    def send_token(text):
        writer({"token": text})

    answer = await call_llm(messages, openai_client, openllm_semaphore, on_token=send_token)

    # Step 6. Add sources
    logger.info("Step 6: add sources")
    answer, sources = add_sources(answer, state["chunks"])
    return {"answer": answer, "sources": sources}
