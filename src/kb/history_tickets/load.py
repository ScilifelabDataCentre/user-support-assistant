"""Load the masked history tickets from an uploaded zip file.

The tickets are masked outside this repo (edge-ticket-exploration, mask_emails.py), which
writes one JSON file per ticket to data/masked_<yyyymmdd-hhmm>/tickets/. That folder is
zipped by hand and uploaded with POST /api/ingestion/tickets (see api/ingestion.py); the
tickets are never stored in this repo.

One masked ticket:
    {"incident_id": "KTH-INC-4492487", "subcategory": "Shiny", "subject": "...",
     "emails": [{"n": 1, "date": "2025-03-02 14:05", "role": "USER", "text": "..."}, ...]}

Loading steps (each function below says which step it implements):

  Step 1. Open the zip from memory (zip_bytes is the content of the uploaded file);
          nothing is written to disk.
  Step 2. Read every .json file in it as one ticket; folders and other files are skipped.
  Step 3. Check every ticket: it must have an incident ID and at least one email,
          and the zip must hold at least one ticket.

get_tickets() runs Steps 1-3 and returns the tickets, sorted by file name. Every
problem with the uploaded file (not a zip, a file that is not UTF-8 JSON, a file that
is not a valid ticket, no tickets at all) is raised as ValueError, so the endpoint
can refuse the upload with 400 Bad Request.
"""

import io
import json
import zipfile
import zlib


def is_ticket_file(name):
    """Step 2: True for a ticket file in the zip: a .json file that is not a hidden
    file (macOS adds "__MACOSX/._<name>.json" entries to the zips it makes)."""
    file_name = name.split("/")[-1]
    if file_name.startswith("."):
        return False
    return file_name.endswith(".json")


def check_ticket(ticket, name):
    """Step 3: raise ValueError if the ticket has no incident ID or no emails."""
    if not isinstance(ticket, dict):
        raise ValueError(f"{name} is not a ticket (expected a JSON object)")
    if not ticket.get("incident_id"):
        raise ValueError(f"{name} has no incident_id")
    if not ticket.get("emails"):
        raise ValueError(f"{name} has no emails")


def read_ticket(zip_file, name):
    """Step 2: read one ticket file from the zip; raise ValueError if it cannot be
    read from the zip, or is not UTF-8 JSON."""
    try:
        ticket_bytes = zip_file.read(name)
    except (zipfile.BadZipFile, zlib.error) as error:
        raise ValueError(f"{name} cannot be read from the zip: {error}") from error
    try:
        ticket_text = ticket_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{name} is not UTF-8 encoded") from error
    try:
        ticket = json.loads(ticket_text)
    except json.JSONDecodeError as error:
        raise ValueError(f"{name} is not valid JSON: {error}") from error
    return ticket


def get_tickets(zip_bytes):
    """Run Steps 1-3: return every masked ticket in the uploaded zip (one JSON file per
    ticket), sorted by file name. Raises ValueError if zip_bytes is not a zip, if a
    file is not a valid ticket, or if the zip holds no tickets."""
    tickets = []
    # Step 1. Open the zip from memory
    try:
        zip_file = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as error:
        raise ValueError("the uploaded file is not a zip file") from error
    with zip_file:
        for name in sorted(zip_file.namelist()):
            # Step 2. Read every .json file as one ticket
            if not is_ticket_file(name):
                continue
            ticket = read_ticket(zip_file, name)

            # Step 3. Check the ticket
            check_ticket(ticket, name)
            tickets.append(ticket)

    # Step 3. Check that the zip held at least one ticket
    if not tickets:
        raise ValueError("the zip holds no ticket (.json) files")
    return tickets
