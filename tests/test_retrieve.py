"""Tests for Step 3 of the retrieve node (ai_agents/nodes/retrieve.py): number the
found chunks and keep their title, text and metadata. Steps 1-2 (embedding API and
Qdrant search) are not tested here."""

from types import SimpleNamespace

from ai_agents.nodes.retrieve import select_chunks, serve_docs_title, ticket_title

DOCS_PAYLOAD = {
    "breadcrumb": ["Application hosting", "Shiny app hosting"],
    "headings": ["Step 6. Create an app"],
    "content": "Click Create.",
    "page_title": "Shiny app hosting",
    "section_url": "https://serve.scilifelab.se/docs/shiny/#wiki-toc-step-6",
    "source_url": "https://serve.scilifelab.se/docs/shiny/",
    "type": "section",
    # Not kept: not a metadata field of the Serve docs
    "chunk_index": 3,
}

TICKET_PAYLOAD = {
    "incident_id": "KTH-INC-1",
    "subject": "App fails to start",
    "subcategory": "Shiny",
    "content": "Ticket: KTH-INC-1 ...",
    # Not kept: not a metadata field of the history tickets
    "n_emails": 2,
}


def make_hit(payload, score):
    """A found point as Qdrant returns it: only .payload and .score are read."""
    return SimpleNamespace(payload=payload, score=score)


# ---------------------------------- titles -----------------------------------

def test_serve_docs_title():
    assert serve_docs_title(DOCS_PAYLOAD) == (
        "Application hosting > Shiny app hosting > Step 6. Create an app"
    )


def test_ticket_title():
    assert ticket_title(TICKET_PAYLOAD) == "Ticket KTH-INC-1: App fails to start (Shiny)"


def test_ticket_title_leaves_out_missing_subject_and_subcategory():
    payload = {"incident_id": "KTH-INC-1", "subject": "", "subcategory": None}
    assert ticket_title(payload) == "Ticket KTH-INC-1"


# ------------------------------- select chunks -------------------------------

def test_select_chunks_numbers_docs_first_then_tickets():
    serve_docs_hits = [make_hit(DOCS_PAYLOAD, 0.9), make_hit(DOCS_PAYLOAD, 0.5)]
    ticket_hits = [make_hit(TICKET_PAYLOAD, 0.8)]
    chunks = select_chunks(serve_docs_hits, ticket_hits)

    numbers_and_sources = []
    for chunk in chunks:
        numbers_and_sources.append((chunk["number"], chunk["source"]))
    assert numbers_and_sources == [
        (1, "serve_docs"),
        (2, "serve_docs"),
        (3, "history_tickets"),
    ]


def test_select_chunks_keeps_text_and_metadata_of_a_docs_chunk():
    chunks = select_chunks([make_hit(DOCS_PAYLOAD, 0.9)], [])
    assert chunks == [{
        "number": 1,
        "source": "serve_docs",
        "title": "Application hosting > Shiny app hosting > Step 6. Create an app",
        "text": "Click Create.",
        "score": 0.9,
        "page_title": "Shiny app hosting",
        "headings": ["Step 6. Create an app"],
        "section_url": "https://serve.scilifelab.se/docs/shiny/#wiki-toc-step-6",
        "source_url": "https://serve.scilifelab.se/docs/shiny/",
        "type": "section",
    }]


def test_select_chunks_keeps_text_and_metadata_of_a_ticket():
    chunks = select_chunks([], [make_hit(TICKET_PAYLOAD, 0.8)])
    assert chunks == [{
        "number": 1,
        "source": "history_tickets",
        "title": "Ticket KTH-INC-1: App fails to start (Shiny)",
        "text": "Ticket: KTH-INC-1 ...",
        "score": 0.8,
        "incident_id": "KTH-INC-1",
        "subcategory": "Shiny",
        "subject": "App fails to start",
    }]


def test_select_chunks_nothing_found():
    assert select_chunks([], []) == []
