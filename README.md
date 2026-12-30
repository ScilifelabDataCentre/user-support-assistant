# User Support Assistant

![Status: Work in Progress](https://img.shields.io/badge/status-work%20in%20progress-yellow)
[![Test and publish Docker image](https://github.com/ScilifelabDataCentre/user-support-assistant/actions/workflows/docker-publish.yml/badge.svg?branch=dev)](https://github.com/ScilifelabDataCentre/user-support-assistant/actions/workflows/docker-publish.yml)

An AI assistant that suggests answers to user support questions for the SciLifeLab Data Centre. It answers with retrieval-augmented generation (RAG) from a knowledge base built from the [SciLifeLab Serve docs](https://serve.scilifelab.se/docs/) and past support tickets (masked), and cites its sources. The answers are suggestions for the support team to review, not replies sent straight to users.

The service is a FastAPI app with a LangGraph RAG pipeline, Qdrant as the vector database and Postgres for the request history.

## Running locally

Settings and secrets are read from `.env` at the repo root (git-ignored, create it yourself). Run all commands from the repo root: `docker compose` reads `.env` from there on its own.

There are three ways to run the service. All use port 8000, so run only one at a time.

### Option A: everything in Docker

The app, Qdrant and Postgres all run in Docker Compose. Use this to check that the service works in a container, as it will in deployment.

```bash
# Build the app image and start all three services in the background
docker compose up -d --build

# Check that they run (Postgres shows "healthy"), and read the app's logs
docker compose ps
docker compose logs -f app

# Open http://127.0.0.1:8000/docs (API) or http://127.0.0.1:8000/demo (chat page, needs ENABLE_DEMO=true in .env)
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

# Start the API server, then open http://127.0.0.1:8000/docs (Authorize with the keys)
python main.py

# Stop the databases when done (containers and data are kept)
docker compose stop
```

### Option C: everything in local Kubernetes (Helm)

The app, Qdrant and Postgres run in the local Kubernetes of Rancher Desktop, installed with the [Helm chart](#deploying-to-kubernetes-helm). Use this to check the chart before it is deployed to a real cluster.

This Qdrant and Postgres are **not** the ones of options A and B: they have their own data, and start empty.

[`values-local.yaml`](charts/user-support-assistant/values-local.yaml) sets the chart up for the local cluster: it uses the image built on your machine (not the one on ghcr.io) and turns off the Gateway (there is none locally).

#### First time only

Turn on Kubernetes once: in Rancher Desktop, open **Preferences → Kubernetes**, tick **Enable Kubernetes** and click **Apply**. It is ready when the status bar shows the Kubernetes version. Then:

```bash
# 1. Build the app image on your machine
docker build -t user-support-assistant:local .

# 2. Create a namespace for the service
kubectl create namespace user-support

# 3. Create the Secret with the passwords and API keys: replace ... with the values in .env
kubectl create secret generic user-support-assistant-secrets -n user-support --from-literal=OPENLLM_API_KEY=... --from-literal=QDRANT_API_KEY=... --from-literal=POSTGRES_PASSWORD=... --from-literal=SERVICE_API_KEY=... --from-literal=SERVICE_ADMIN_API_KEY=...

# 4. Install the chart
helm upgrade --install user-support-assistant charts/user-support-assistant -n user-support -f charts/user-support-assistant/values-local.yaml

# 5. Check that the three pods run (READY 1/1 and Running; it takes a minute or two)
kubectl get pods -n user-support

# 6. Reach the app at http://127.0.0.1:8000/docs (runs until Ctrl+C; stop option A's app first, it holds port 8000)
kubectl port-forward -n user-support svc/user-support-assistant-app 8000:8000

# 7. Fill the knowledge base: in http://127.0.0.1:8000/docs run POST /api/ingestion/serve-docs,
#    and POST /api/ingestion/tickets with the zip of the masked tickets.
#    Until then, questions fail with "Collection ... doesn't exist". The data is kept,
#    also when the services are stopped or Rancher Desktop restarts.
```

#### Every time

The services keep their state across restarts of Rancher Desktop: running services start again with it, stopped ones stay stopped. So stop them when you are done, if you do not want them to run the next time you open Rancher Desktop.

**Start** the three services (if you stopped them):

```bash
kubectl scale -n user-support deploy/user-support-assistant-app statefulset/user-support-assistant-qdrant statefulset/user-support-assistant-postgres --replicas=1
```

**Check** that they run (`READY 1/1` and `Running`; it only shows the state, it starts nothing):

```bash
kubectl get pods -n user-support
```

**Reach the app** at http://127.0.0.1:8000/docs (API) or http://127.0.0.1:8000/demo (chat page). Runs until Ctrl+C, or until the app restarts. Stop option A's app first: it holds port 8000.

```bash
kubectl port-forward -n user-support svc/user-support-assistant-app 8000:8000
```

**Reach the Qdrant dashboard** at http://localhost:6333/dashboard, with the `QDRANT_API_KEY` of `.env` (in a second terminal; stop option A's Qdrant first: it holds port 6333)

```bash
kubectl port-forward -n user-support svc/user-support-assistant-qdrant 6333:6333
```

**Stop** the three services when you are done (the data is kept; they stay stopped until you start them, also after Rancher Desktop restarts):

```bash
kubectl scale -n user-support deploy/user-support-assistant-app statefulset/user-support-assistant-qdrant statefulset/user-support-assistant-postgres --replicas=0
```

Or **quit Rancher Desktop** (tray icon → **Quit**; closing the window keeps it running): everything stops, and the running services start again when you open it.

#### Logs

`-f` keeps printing new lines; Ctrl+C to stop.

```bash
# The app
kubectl logs -n user-support -f deploy/user-support-assistant-app

# Qdrant and Postgres
kubectl logs -n user-support -f statefulset/user-support-assistant-qdrant
kubectl logs -n user-support -f statefulset/user-support-assistant-postgres
```

Or in the Rancher Desktop dashboard: **Workloads → Pods**, namespace `user-support`, **⋮ → View Logs** on a pod.

#### After changing the code

Run all three, in this order:

```bash
# 1. Rebuild the image with the new code
docker build -t user-support-assistant:local .

# 2. Restart the app, so it starts from the new image (the databases keep running)
kubectl rollout restart -n user-support deploy/user-support-assistant-app

# 3. Start the port-forward again: the restart ends it
kubectl port-forward -n user-support svc/user-support-assistant-app 8000:8000
```

#### After changing the chart

After a change in `charts/user-support-assistant/`: run step 4 again, then the port-forward.

#### Remove

```bash
# Remove the services (the data disks are kept)
helm uninstall user-support-assistant -n user-support

# Remove everything, also the data and the Secret: then start again from step 2
kubectl delete namespace user-support
```

## Deploying to Kubernetes (Helm)

The Helm chart in [`charts/user-support-assistant/`](charts/user-support-assistant/) runs the same three services as `docker-compose.yml` in a Kubernetes cluster:

| docker-compose.yml               | In the chart                                                                                       |
| -------------------------------- | -------------------------------------------------------------------------------------------------- |
| `app` service                    | Deployment (image from ghcr.io, runs as `appuser`) and a Service                                  |
| `qdrant`, `postgres` services    | One StatefulSet each, with a persistent disk, running as non-root users                           |
| `.env`                           | A ConfigMap (settings, from `values.yaml`) and a Secret (passwords and keys, created outside the chart) |
| `ports: "8000:8000"`             | A Gateway API `HTTPRoute`: the cluster's Gateway sends requests for the app's hostname to the app |
| `depends_on: service_healthy`    | An init container that waits until Postgres accepts connections                                    |

Qdrant and Postgres get no route from outside the cluster, and a NetworkPolicy lets only the app's pods connect to them. The app's route only lets in the client IPs of `gateway.allowedCIDRs` (an NGINX Gateway Fabric `SnippetsFilter`, as in serve-charts); other addresses get 403.

```bash
# 1. Create the Secret with the passwords and API keys (once per namespace; never in git)
kubectl create secret generic user-support-assistant-secrets \
  --from-literal=OPENLLM_API_KEY=... \
  --from-literal=QDRANT_API_KEY=... \
  --from-literal=POSTGRES_PASSWORD=... \
  --from-literal=SERVICE_API_KEY=... \
  --from-literal=SERVICE_ADMIN_API_KEY=...

# 2. Set the Gateway, hostname and allowed IPs: copy the gateway section of values.yaml to my-values.yaml
#    and fill in the values from the cluster admins

# 3. Install, or upgrade after a change
helm upgrade --install user-support-assistant charts/user-support-assistant -f my-values.yaml

# Check the pods, and read the app's logs
kubectl get pods -l app.kubernetes.io/instance=user-support-assistant
kubectl logs -f deploy/user-support-assistant-app

# Check the chart without a cluster: lint it, and print the YAML it generates
helm lint charts/user-support-assistant
helm template user-support-assistant charts/user-support-assistant
```

All settings, with comments, are in [`values.yaml`](charts/user-support-assistant/values.yaml). While the image on ghcr.io is private, the cluster also needs a pull secret (`app.imagePullSecrets`).

## Repository structure

```text
.
├── main.py                 # Entry point: python main.py starts the API server
├── requirements.txt        # Python dependencies, including the test tools (pytest, pytest-cov)
├── pytest.ini              # pytest settings: import from src/, find tests in tests/
├── Dockerfile              # App image: runs main.py as an unprivileged user
├── .dockerignore           # Files kept out of the image build (.env, tests, notebooks, ...)
├── docker-compose.yml      # The app, Qdrant (vector DB) and Postgres
├── charts/user-support-assistant/  # Helm chart: the same three services in Kubernetes
│   ├── values.yaml             # All settings of the chart, with comments
│   ├── values-local.yaml       # Overrides for the local Kubernetes of Rancher Desktop
│   └── templates/              # The Kubernetes resources (Deployment, StatefulSets, HTTPRoute, ...)
├── .env                    # Local settings and secrets (git-ignored, create it yourself)
├── src/
│   ├── app.py              # FastAPI application: routers, startup (clients, DB, RAG graph), /demo mount (if enabled)
│   ├── api/                # HTTP endpoints
│   │   ├── auth.py             # API key check of the /api endpoints
│   │   ├── health.py           # GET  /health
│   │   ├── support.py          # POST /api/support/answer and /feedback: answer a question, rate an answer; GET /api/support/auth-check: test the API key
│   │   └── ingestion.py        # POST /api/ingestion/...: build the knowledge base collections
│   ├── ai_agents/          # RAG graph (LangGraph) that answers questions
│   │   ├── llm_chat.py         # llm_chat_stream(): run the graph for one question, stream the answer, then request id + sources
│   │   ├── state.py            # RagState: data passed between the nodes
│   │   ├── graph/
│   │   │   └── rag_graph.py    # build_rag_graph(): the RAG steps and how the nodes connect
│   │   ├── nodes/              # One file per node
│   │   │   ├── guard.py            # Step 0: block prompt injection
│   │   │   ├── retrieve.py         # Steps 1-3: find the chunks for the question
│   │   │   └── generate_answer.py  # Steps 4-6: generate the answer (streamed) with sources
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
│   │   └── support_requests.py # Save each request to POST /api/support/answer, and its feedback
│   ├── core/               # Setup shared by the rest of the code
│   │   ├── config.py           # Settings from environment variables (.env locally)
│   │   ├── clients.py          # Shared async clients (LLM / embedding API, Qdrant)
│   │   └── logging_setup.py    # Logging with a per-request id
│   └── demo/
│       └── gradio_app.py   # Gradio chat page, served at /demo (off by default)
├── tests/                  # Unit tests (pytest), no external services needed
│   ├── test_guard.py           # Prompt injection rules: attacks blocked, normal questions not
│   ├── test_retrieve.py        # Step 3: number the found chunks, keep their metadata
│   ├── test_generate_answer.py # Steps 4-6: build the prompt, stream the LLM answer, add the "Sources:" list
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
| [Support API](src/api/support.py)               | `POST /api/support/answer`: takes a user's question (at most 15,000 characters; and optionally a ticket ID and email ID) and streams the suggested answer as Server-Sent Events: `token` events (`{"text"}`) with the draft as the LLM writes it, then one `done` event (`{request_id, answer, sources}`) with the final answer, or one `error` event (`{"message"}`) if answering failed. `POST /api/support/feedback`: saves a like (`up`), a dislike (`down`) or no rating (`null`), and an optional comment, for that `request_id`. `GET /api/support/auth-check`: answers 204 if the API key is right (401 if not), for the extension's "Test connection". |
| [Ingestion API](src/api/ingestion.py)           | `POST /api/ingestion/serve-docs` and `POST /api/ingestion/tickets`: build the knowledge base collections in Qdrant.                               |
| [Health API](src/api/health.py)                 | `GET /health`: returns `{"status": "ok"}` while the service is running.                                                                           |
| [RAG graph](src/ai_agents/graph/rag_graph.py)   | LangGraph pipeline that answers a question: guard (block prompt injection) → retrieve (find chunks) → generate answer (LLM).                      |
| [Knowledge base](src/kb/ingestion.py)           | Builds the knowledge base from two sources, the SciLifeLab Serve docs and the masked history tickets: crawl / load → chunk → embed → deploy.        |
| [Request history](src/db/schema.sql)            | Saves every question to the user support API in Postgres: the question, whether it was blocked, the retrieved chunks and the suggested response. |
| [Settings](src/core/config.py)                  | Reads settings and secrets from environment variables (`.env` locally).                                                                        |
| [Gradio demo](src/demo/gradio_app.py)           | Chat page for trying the assistant in the browser, served at `/demo`. For local use only: it has no login, so it is off unless `ENABLE_DEMO=true`. |
| [`Dockerfile`](Dockerfile)                      | Builds the app image (Python 3.12, the dependencies and `src/`) that runs as an unprivileged user.                                                |
| [`docker-compose.yml`](docker-compose.yml)      | Runs the whole application locally: the app, Qdrant (vector database) and Postgres.                                                               |
| [Helm chart](charts/user-support-assistant/)    | Deploys the app, Qdrant and Postgres to Kubernetes, reachable from outside through a Gateway API `HTTPRoute`.                                     |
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
