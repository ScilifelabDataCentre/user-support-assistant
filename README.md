# User Support Assistant

![Status: Work in Progress](https://img.shields.io/badge/status-work%20in%20progress-yellow)
[![Test and publish Docker image](https://github.com/ScilifelabDataCentre/user-support-assistant/actions/workflows/docker-publish.yml/badge.svg?branch=dev)](https://github.com/ScilifelabDataCentre/user-support-assistant/actions/workflows/docker-publish.yml)

An AI assistant that suggests answers to user support questions for the SciLifeLab Data Centre. It answers with retrieval-augmented generation (RAG) from a knowledge base built from the [SciLifeLab Serve docs](https://serve.scilifelab.se/docs/) and past support tickets (masked), and cites its sources. The answers are suggestions for the support team to review, not replies sent straight to users.

The service is a FastAPI app with a LangGraph RAG pipeline, Qdrant as the vector database and Postgres for the request history.

## Running locally

Settings and secrets are read from `.env` at the repo root (git-ignored, create it yourself). Run all commands from the repo root: `docker compose` reads `.env` from there on its own.

There are two ways to run the service. Both use port 8000, so run only one at a time.

### Option A: everything in Docker

The app, Qdrant and Postgres all run in Docker Compose. Use this to check that the service works in a container, as it will in deployment.

```bash
# Build the app image and start all three services in the background
docker compose up -d --build

# Check that they run (Postgres shows "healthy"), and read the app's logs
docker compose ps
docker compose logs -f app

# Open http://127.0.0.1:8000/docs (API) or http://127.0.0.1:8000/demo (chat page)
curl http://127.0.0.1:8000/health

# After changing the code: rebuild and restart the app
docker compose up -d --build app

# Stop only the app (the databases keep running); start it again
docker compose stop app
docker compose start app

# Stop everything (containers and data are kept)
docker compose stop
```

The services restart on their own (`restart: unless-stopped`), also after Docker Desktop restarts, until you stop them.

The app image is built from the [`Dockerfile`](Dockerfile) and runs as an unprivileged user (`appuser`), not root. `.env` is not copied into the image: Compose passes its values to the container as environment variables at start-up. In the container the app reaches the databases by service name, so [`docker-compose.yml`](docker-compose.yml) overrides these `.env` values: `QDRANT_URL`, `POSTGRES_HOST`, `POSTGRES_PORT`, `HOST`, `PORT` and `RELOAD`.

### Option B: databases in Docker, app on your machine

Use this for day-to-day development and debugging (breakpoints, auto-reload). The app reads `.env` itself, with the local addresses (`localhost` / `127.0.0.1`).

```bash
# Install Python dependencies
pip install -r requirements.txt

# Start only the databases (Qdrant and Postgres) in the background
docker compose up -d qdrant postgres

# If the app also runs in Docker (option A), stop it first: it holds port 8000
docker compose stop app

# Start the API server, then open http://127.0.0.1:8000/docs
python main.py

# Stop the databases when done (containers and data are kept)
docker compose stop
```

## Repository structure

```text
.
├── main.py                 # Entry point: python main.py starts the API server
├── requirements.txt        # Python dependencies, including the test tools (pytest, pytest-cov)
├── pytest.ini              # pytest settings: import from src/, find tests in tests/
├── Dockerfile              # App image: runs main.py as an unprivileged user
├── .dockerignore           # Files kept out of the image build (.env, tests, notebooks, ...)
├── docker-compose.yml      # The app, Qdrant (vector DB) and Postgres
├── .env                    # Local settings and secrets (git-ignored, create it yourself)
├── src/
│   ├── app.py              # FastAPI application: routers, startup (clients, DB, RAG graph), /demo mount
│   ├── api/                # HTTP endpoints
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
├── .config/                # Tool config: renovate
├── .development-guidelines-version  # Version of the development-guidelines this repo aligns with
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
| [Settings](src/core/config.py)                  | Reads settings and secrets from environment variables (`.env` locally).                                                                        |
| [Gradio demo](src/demo/gradio_app.py)           | Chat page for trying the assistant in the browser, served at `/demo`.                                                                             |
| [`Dockerfile`](Dockerfile)                      | Builds the app image (Python 3.12, the dependencies and `src/`) that runs as an unprivileged user.                                                |
| [`docker-compose.yml`](docker-compose.yml)      | Runs the whole application locally: the app, Qdrant (vector database) and Postgres.                                                               |
| [Docker image workflow](.github/workflows/docker-publish.yml) | On a pull request: runs the unit tests and builds the image. On a push to `dev`: also publishes the image to `ghcr.io/scilifelabdatacentre/user-support-assistant`, tagged `dev` and `sha-<commit>`. |

### Repository tooling

From the [SciLifeLab Data Centre template](https://github.com/ScilifelabDataCentre/data-centre-template).

| Configuration                                                        | Purpose                                                                                                     |
| -------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| [ADRs](docs/architecture/decisions/)                                 | Architecture Decision Records for this repository.                                                          |
| [`.development-guidelines-version`](.development-guidelines-version) | Version of the [development guidelines](https://github.com/ScilifelabDataCentre/development-guidelines) this repository follows; Renovate flags new versions. |
| [`CODEOWNERS`](.github/CODEOWNERS)                                   | Who is responsible for the contents of this repository.                                                     |
| [Pull request template](.github/pull_request_template.md)            | Pre-fills the description of new pull requests.                                                             |
| [Renovate](.config/renovate/README.md)                               | Keeps dependencies up to date with the Data Centre's shared Renovate preset.                                |
