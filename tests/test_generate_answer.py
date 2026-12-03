"""Tests for the steps of the generate_answer node that only compute
(ai_agents/nodes/generate_answer.py): the prompt (Step 4) and the "Sources:" list
(Step 6). The LLM call (Step 5) is not tested."""

from ai_agents.nodes.generate_answer import (
    add_sources,
    build_prompt,
    cited_numbers,
    remove_citations,
)
from ai_agents.prompts.generate_answer_prompt import NO_CHUNKS, SYSTEM_PROMPT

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
