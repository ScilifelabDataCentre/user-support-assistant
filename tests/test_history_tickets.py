"""Tests for loading the masked history tickets from a zip (kb/history_tickets/load.py)
and turning them into chunks (kb/history_tickets/chunk.py)."""

import io
import json
import zipfile

import pytest

from kb.history_tickets.chunk import MAX_EMBED_CHARS, chunk_ticket, format_ticket
from kb.history_tickets.load import get_tickets


def make_ticket(incident_id="KTH-INC-1", subcategory="Shiny", subject="App fails to start"):
    """A masked ticket with two emails, stored out of order."""
    return {
        "incident_id": incident_id,
        "subcategory": subcategory,
        "subject": subject,
        "emails": [
            {"n": 2, "date": "2025-03-03 09:12", "role": "SUPPORT", "text": "Check port 3838."},
            {"n": 1, "date": "2025-03-02 14:05", "role": "USER", "text": "  My app fails.  "},
        ],
    }


def make_zip(files):
    """A zip in memory with the given {name: content} files; content is str or bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zip_file:
        for name, content in files.items():
            zip_file.writestr(name, content)
    return buffer.getvalue()


# ----------------------------------- load ------------------------------------

def test_get_tickets_reads_json_files_sorted_by_name():
    zip_bytes = make_zip({
        "tickets/b.json": json.dumps(make_ticket("KTH-INC-2")),
        "tickets/a.json": json.dumps(make_ticket("KTH-INC-1")),
        # Skipped: macOS metadata and a file that is not JSON
        "__MACOSX/tickets/._a.json": b"\x00\x01",
        "tickets/README.txt": "not a ticket",
    })
    tickets = get_tickets(zip_bytes)

    incident_ids = []
    for ticket in tickets:
        incident_ids.append(ticket["incident_id"])
    assert incident_ids == ["KTH-INC-1", "KTH-INC-2"]


def test_get_tickets_refuses_a_file_that_is_not_a_zip():
    with pytest.raises(ValueError, match="not a zip"):
        get_tickets(b"plain text")


def test_get_tickets_refuses_a_zip_without_tickets():
    with pytest.raises(ValueError, match="no ticket"):
        get_tickets(make_zip({"notes.txt": "hello"}))


def test_get_tickets_refuses_invalid_json():
    with pytest.raises(ValueError, match="not valid JSON"):
        get_tickets(make_zip({"a.json": "{not json"}))


def test_get_tickets_refuses_a_file_that_is_not_utf8():
    with pytest.raises(ValueError, match="not UTF-8"):
        get_tickets(make_zip({"a.json": "{\"subject\": \"å\"}".encode("latin-1")}))


def test_get_tickets_refuses_a_ticket_without_incident_id():
    ticket = make_ticket()
    del ticket["incident_id"]
    with pytest.raises(ValueError, match="no incident_id"):
        get_tickets(make_zip({"a.json": json.dumps(ticket)}))


def test_get_tickets_refuses_a_ticket_without_emails():
    ticket = make_ticket()
    ticket["emails"] = []
    with pytest.raises(ValueError, match="no emails"):
        get_tickets(make_zip({"a.json": json.dumps(ticket)}))


# ----------------------------------- chunk -----------------------------------

def test_format_ticket_writes_header_then_emails_in_order():
    assert format_ticket(make_ticket()) == (
        "Ticket: KTH-INC-1 | Subcategory: Shiny\n"
        "Subject: App fails to start\n"
        "\n"
        "[Email 1 | User | 2025-03-02 14:05]\n"
        "My app fails.\n"
        "\n"
        "[Email 2 | Support | 2025-03-03 09:12]\n"
        "Check port 3838."
    )


def test_format_ticket_leaves_out_missing_subcategory_and_subject():
    # A missing subcategory is NaN in the export
    ticket = make_ticket(subcategory=float("nan"), subject=None)
    header = format_ticket(ticket).split("\n\n")[0]
    assert header == "Ticket: KTH-INC-1"


def test_chunk_ticket_metadata():
    chunk = chunk_ticket(make_ticket())
    assert chunk["source"] == "history_tickets"
    assert chunk["incident_id"] == "KTH-INC-1"
    assert chunk["subcategory"] == "Shiny"
    assert chunk["first_date"] == "2025-03-02 14:05"
    assert chunk["last_date"] == "2025-03-03 09:12"
    assert chunk["n_emails"] == 2
    assert chunk["n_user_emails"] == 1
    assert chunk["n_support_emails"] == 1
    assert chunk["truncated"] is False
    assert chunk["text"] == chunk["content"]
    # Same incident ID: same id
    assert chunk["id"] == chunk_ticket(make_ticket())["id"]
    assert chunk["id"] != chunk_ticket(make_ticket("KTH-INC-2"))["id"]


def test_chunk_ticket_cuts_long_text_for_embedding_but_keeps_content():
    ticket = make_ticket()
    ticket["emails"][0]["text"] = "x" * (MAX_EMBED_CHARS + 100)
    chunk = chunk_ticket(ticket)
    assert chunk["truncated"] is True
    assert len(chunk["text"]) == MAX_EMBED_CHARS
    assert len(chunk["content"]) > MAX_EMBED_CHARS
