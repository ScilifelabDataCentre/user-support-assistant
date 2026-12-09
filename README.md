# User Support Assistant

![Status: Work in Progress](https://img.shields.io/badge/status-work%20in%20progress-yellow)
[![Lychee Link Checker](https://github.com/ScilifelabDataCentre/user-support-assistant/actions/workflows/lychee-main.yml/badge.svg?branch=main)](https://github.com/ScilifelabDataCentre/user-support-assistant/actions/workflows/lychee-main.yml)

An AI assistant that suggests answers to user support questions for the SciLifeLab Data Centre. It answers with retrieval-augmented generation (RAG) from a knowledge base built from the [SciLifeLab Serve docs](https://serve.scilifelab.se/docs/) and past support tickets (masked), and cites its sources. The answers are suggestions for the support team to review, not replies sent straight to users.

The service is a FastAPI app with a LangGraph RAG pipeline, Qdrant as the vector database and Postgres for the request history.

## Running locally

Settings and secrets are read from `.env` at the repo root (git-ignored). Run all commands from the repo root.

The `/api` endpoints need an API key, sent as `Authorization: Bearer <API key>`:

| Setting                 | Endpoints                               | Who has it                       |
| ----------------------- | --------------------------------------- | -------------------------------- |
| `SERVICE_API_KEY`       | `POST /api/user-support`                | The team (browser extension)     |
| `SERVICE_ADMIN_API_KEY` | `POST /api/ingestion/...`               | Admins only                      |

Set both in `.env` (locally any values, e.g. `SERVICE_API_KEY=local-dev-key` and `SERVICE_ADMIN_API_KEY=local-admin-key`); the app does not start without them. On the API docs page, press **Authorize** and paste the keys once (one box per key).

```bash
# Install Python dependencies
pip install -r requirements.txt

# Start the databases (Qdrant and Postgres) in the background
docker compose up -d

# Start the API server, then open http://127.0.0.1:8000/docs (Authorize with the keys)
python main.py

# Stop the databases when done (containers and data are kept)
docker compose stop
```

## Repository structure

```text
.
├── main.py                 # Entry point: python main.py starts the API server
├── requirements.txt        # Python dependencies
├── requirements-dev.txt    # Test dependencies (pytest, pytest-cov), on top of requirements.txt
├── pytest.ini              # pytest settings: import from src/, find tests in tests/
├── docker-compose.yml      # Local databases: Qdrant (vector DB) and Postgres
├── .env                    # Local settings and secrets (git-ignored, create it yourself)
├── src/
│   ├── app.py              # FastAPI application: routers, startup (clients, DB, RAG graph), /demo mount
│   ├── api/                # HTTP endpoints
│   │   ├── auth.py             # API key check of the /api endpoints
│   │   ├── health.py           # GET  /health
│   │   ├── user_support.py     # POST /api/user-support: answer a user's question
│   │   └── ingestion.py        # POST /api/ingestion/...: build the knowledge base collections
│   ├── ai_agents/          # RAG graph (LangGraph) that answers questions
│   │   ├── llm_chat.py         # llm_chat(): run the graph for one question, return answer + sources
│   │   ├── state.py            # RagState: data passed between the nodes
│   │   ├── graph/
│   │   │   └── rag_graph.py    # build_rag_graph(): the RAG steps and how the nodes connect
│   │   ├── nodes/              # One file per node
│   │   │   ├── guard.py            # Step 0: block prompt injection
│   │   │   ├── retrieve.py         # Steps 1-3: find the chunks for the question
│   │   │   └── generate_answer.py  # Steps 4-6: generate the answer with sources
│   │   └── prompts/
│   │       └── generate_answer_prompt.py  # Prompts of the generate_answer node
│   ├── kb/                 # Knowledge base ingestion
│   │   ├── ingestion.py        # Ingestion per source, each to its own Qdrant collection
│   │   ├── embed.py            # Embed chunks (shared by both sources)
│   │   ├── deploy.py           # Upload embedded chunks to Qdrant (shared by both sources)
│   │   ├── serve_docs/         # Source 1: SciLifeLab Serve docs
│   │   │   ├── crawl.py            # Crawl serve.scilifelab.se/docs into markdown
│   │   │   └── chunk.py            # Split the pages into chunks
│   │   └── history_tickets/    # Source 2: masked history tickets
│   │       ├── load.py             # Load tickets from an uploaded zip file
│   │       └── chunk.py            # One ticket = one chunk
│   ├── db/                 # Persistent storage in Postgres
│   │   ├── schema.sql          # Tables, created at startup
│   │   └── support_requests.py # Save each request to POST /api/user-support
│   ├── core/               # Setup shared by the rest of the code
│   │   ├── config.py           # Settings from environment variables (.env locally)
│   │   ├── clients.py          # Shared async clients (LLM / embedding API, Qdrant)
│   │   └── logging_setup.py    # Logging with a per-request id
│   └── demo/
│       └── gradio_app.py   # Gradio chat page, served at /demo
├── tests/                  # Unit tests (pytest), no external services needed
│   ├── test_guard.py           # Prompt injection rules: attacks blocked, normal questions not
│   ├── test_retrieve.py        # Step 3: number the found chunks, keep their metadata
│   ├── test_generate_answer.py # Steps 4 and 6: build the prompt, add the "Sources:" list
│   ├── test_serve_docs_chunk.py # Chunking rules of the Serve docs pages
│   ├── test_history_tickets.py # Load tickets from a zip, one ticket = one chunk
│   └── test_deploy.py          # Upload to Qdrant, with a fake in-memory Qdrant client
├── docs/architecture/decisions/     # Architecture Decision Records (ADRs)
├── instructions/           # Templates for user-facing instructions
├── .github/                # GitHub config: workflows, PR template, CODEOWNERS
├── .config/                # Tool config: cspell, lychee, renovate
├── .development-guidelines-version  # Version of the development-guidelines this repo aligns with
├── CITATION.cff            # How to cite this repository
└── README.md
```

## Repository contents

### Application

| Component                                       | Purpose                                                                                                                                           |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| [User support API](src/api/user_support.py)     | `POST /api/user-support`: takes a user's question (and optionally a ticket ID) and returns a suggested answer with its sources.                   |
| [Ingestion API](src/api/ingestion.py)           | `POST /api/ingestion/serve-docs` and `POST /api/ingestion/tickets`: build the knowledge base collections in Qdrant.                               |
| [Health API](src/api/health.py)                 | `GET /health`: returns `{"status": "ok"}` while the service is running.                                                                           |
| [RAG graph](src/ai_agents/graph/rag_graph.py)   | LangGraph pipeline that answers a question: guard (block prompt injection) → retrieve (find chunks) → generate answer (LLM).                      |
| [Knowledge base](src/kb/ingestion.py)           | Builds the knowledge base from two sources, the SciLifeLab Serve docs and the masked history tickets: crawl / load → chunk → embed → deploy.        |
| [Request history](src/db/schema.sql)            | Saves every question to the user support API in Postgres: the question, whether it was blocked, the retrieved chunks and the suggested response. |
| [Settings](src/core/config.py)                  | Reads settings and secrets from environment variables (`.env` locally).                                                                           |
| [Gradio demo](src/demo/gradio_app.py)           | Chat page for trying the assistant in the browser, served at `/demo`.                                                                             |
| [`docker-compose.yml`](docker-compose.yml)      | Local Qdrant (vector database) and Postgres for development.                                                                                      |

### Repository tooling

From the [SciLifeLab Data Centre template](https://github.com/ScilifelabDataCentre/data-centre-template).

| Configuration                                                        | Purpose                                                                                                     |
| -------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| [ADRs](docs/architecture/decisions/)                                 | Architecture Decision Records for this repository.                                                          |
| [`.development-guidelines-version`](.development-guidelines-version) | Version of the [development guidelines](https://github.com/ScilifelabDataCentre/development-guidelines) this repository follows; Renovate flags new versions. |
| [`CITATION.cff`](CITATION.cff)                                       | Tells others how to cite this repository and enables the `Cite this repository` link on GitHub.             |
| [`CODEOWNERS`](.github/CODEOWNERS)                                   | Who is responsible for the contents of this repository.                                                     |
| [Pull request template](.github/pull_request_template.md)            | Pre-fills the description of new pull requests.                                                             |
| [CSpell](.config/cspell/README.md)                                   | Spell checks the files changed in a PR.                                                                     |
| [Lychee](.config/lychee/README.md)                                   | Checks that all links in the repository work.                                                               |
| [Renovate](.config/renovate/README.md)                               | Keeps dependencies up to date with the Data Centre's shared Renovate preset.                                |
