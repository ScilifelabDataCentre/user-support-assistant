"""Tests for the generate_answer node (ai_agents/nodes/generate_answer.py): the prompt
(Step 4), the streamed LLM call (Step 5) and the "Sources:" list (Step 6). No LLM is
used: FakeOpenAIClient streams fixed pieces of an answer."""

import asyncio
from functools import partial
from types import SimpleNamespace

import pytest
from langgraph.graph import END, START, StateGraph

from ai_agents.nodes.generate_answer import (
    add_sources,
    build_prompt,
    call_llm,
    cited_numbers,
    generate_answer,
    remove_citations,
)
from ai_agents.prompts.generate_answer_prompt import NO_CHUNKS, SYSTEM_PROMPT
from ai_agents.state import RagState
from core import config

DOCS_CHUNK = {
    "number": 1,
    "source": "serve_docs",
    "title": "Application hosting > Shiny app hosting > Step 6. Create an app",
    "text": "Click Create.",
    "page_title": "Shiny app hosting",
    "headings": ["Step 6. Create an app"],
    "section_url": "https://serve.scilifelab.se/docs/shiny/#wiki-toc-step-6",
    "source_url": "https://serve.scilifelab.se/docs/shiny/",
    "type": "section",
}

TICKET_CHUNK = {
    "number": 2,
    "source": "history_tickets",
    "title": "Ticket KTH-INC-1: App fails to start (Shiny)",
    "text": "Ticket: KTH-INC-1 ...",
    "incident_id": "KTH-INC-1",
    "subcategory": "Shiny",
    "subject": "App fails to start",
}


# ------------------------------ Step 4: prompt -------------------------------

def test_build_prompt_puts_docs_and_tickets_in_their_sections():
    messages = build_prompt("How do I create an app?", [DOCS_CHUNK, TICKET_CHUNK])
    assert messages[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert messages[1]["role"] == "user"

    docs_section, tickets_section, question = messages[1]["content"].split("\n\n===\n\n")
    assert docs_section == (
        "Documentation chunks:\n\n"
        "[1] Application hosting > Shiny app hosting > Step 6. Create an app\n"
        "Link: https://serve.scilifelab.se/docs/shiny/#wiki-toc-step-6\n\n"
        "Click Create."
    )
    assert tickets_section == (
        "Past support tickets:\n\n"
        "[2] Ticket KTH-INC-1: App fails to start (Shiny)\n\n"
        "Ticket: KTH-INC-1 ..."
    )
    assert question == "Question: How do I create an app?"


def test_build_prompt_says_when_a_section_has_no_chunks():
    messages = build_prompt("Hi?", [DOCS_CHUNK])
    assert "Past support tickets:\n\n" + NO_CHUNKS in messages[1]["content"]


# ------------------------------ Step 6: sources ------------------------------

def test_cited_numbers():
    assert cited_numbers("Do this [1]. Then that [1, 3].") == {1, 3}


def test_cited_numbers_ignores_code_indexes():
    assert cited_numbers("Use x[1] in the code.") == set()


def test_remove_citations():
    assert remove_citations("Do this [1]. Then that [2][3].") == "Do this. Then that."


def test_add_sources_renumbers_cited_chunks_and_appends_list():
    # Chunk 1 is not cited: the ticket (chunk 2) becomes source 1
    answer, sources = add_sources("Restart the app [2].", [DOCS_CHUNK, TICKET_CHUNK])

    assert answer == (
        "Restart the app.\n\n"
        "Sources:\n"
        "[1] Ticket KTH-INC-1: App fails to start (Shiny)"
    )
    assert sources == [{
        "number": 1,
        "source": "history_tickets",
        "incident_id": "KTH-INC-1",
        "subcategory": "Shiny",
        "subject": "App fails to start",
    }]


def test_add_sources_docs_source_line_has_link():
    answer, sources = add_sources("Click Create [1].", [DOCS_CHUNK, TICKET_CHUNK])
    assert answer.endswith(
        "Sources:\n"
        "[1] Application hosting > Shiny app hosting > Step 6. Create an app: "
        "https://serve.scilifelab.se/docs/shiny/#wiki-toc-step-6"
    )
    assert len(sources) == 1
    assert sources[0]["section_url"] == DOCS_CHUNK["section_url"]


def test_add_sources_nothing_cited_gives_no_sources_list():
    answer, sources = add_sources("I could not find the answer.", [DOCS_CHUNK])
    assert answer == "I could not find the answer."
    assert sources == []


# ---------------------------- Step 5: call the LLM ---------------------------

def stream_chunk(text):
    """One chunk of a streamed chat completion, with text as its content."""
    delta = SimpleNamespace(content=text)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])


class FakeStream:
    """The async iterator chat.completions.create(stream=True) returns."""

    def __init__(self, pieces):
        self.pieces = pieces

    async def __aiter__(self):
        # A role-only chunk and a usage-only chunk, as some servers send
        yield stream_chunk(None)
        for piece in self.pieces:
            yield stream_chunk(piece)
        yield SimpleNamespace(choices=[])


class FakeOpenAIClient:
    """The AsyncOpenAI methods call_llm uses; the answer comes in fixed pieces."""

    def __init__(self, pieces):
        self.pieces = pieces
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def with_options(self, **options):
        return self

    async def create(self, **request):
        assert request["stream"] is True
        self.request = request
        return FakeStream(self.pieces)


def test_call_llm_streams_pieces_and_returns_stripped_answer():
    client = FakeOpenAIClient(["\n\nUse the", " form [1].\n"])
    tokens = []
    answer = asyncio.run(call_llm([], client, asyncio.Semaphore(1), on_token=tokens.append))
    assert tokens == ["\n\nUse the", " form [1].\n"]
    assert answer == "Use the form [1]."


@pytest.mark.parametrize("enable_thinking", [False, True])
def test_call_llm_sends_the_thinking_setting(monkeypatch, enable_thinking):
    monkeypatch.setattr(config, "LLM_ENABLE_THINKING", enable_thinking)
    client = FakeOpenAIClient(["Use the form."])
    asyncio.run(call_llm([], client, asyncio.Semaphore(1)))
    assert client.request["extra_body"] == {"chat_template_kwargs": {"enable_thinking": enable_thinking}}


def test_generate_answer_node_writes_tokens_to_the_graph_stream():
    client = FakeOpenAIClient(["Click", " Create. [1]"])
    graph = StateGraph(RagState)
    graph.add_node("generate_answer",
                   partial(generate_answer, openai_client=client, openllm_semaphore=asyncio.Semaphore(1)))
    graph.add_edge(START, "generate_answer")
    graph.add_edge("generate_answer", END)
    rag_graph = graph.compile()

    async def run():
        tokens = []
        final_state = None
        state = {"question": "How do I create an app?", "chunks": [DOCS_CHUNK]}
        async for mode, chunk in rag_graph.astream(state, stream_mode=["custom", "values"]):
            if mode == "custom":
                tokens.append(chunk["token"])
            else:
                final_state = chunk
        return tokens, final_state

    tokens, final_state = asyncio.run(run())
    assert tokens == ["Click", " Create. [1]"]
    assert final_state["answer"].startswith("Click Create.\n\nSources:\n[1] ")
    assert final_state["sources"][0]["number"] == 1
