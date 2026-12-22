"""User support assistant: the FastAPI application.

Endpoints:
  GET  /health           health check (see api/health.py)
  POST /api/ingestion/serve-docs  start a Serve docs ingestion (see api/ingestion.py)
  POST /api/ingestion/tickets     start a history tickets ingestion from an uploaded zip
                                  of masked tickets (see api/ingestion.py)
  POST /api/support/answer        answer a user's question with RAG, streamed as
                                  Server-Sent Events (see api/support.py)
  POST /api/support/feedback      save a like or dislike for one answer (see api/support.py)
  GET  /demo             Gradio chat page to try the assistant (see demo/gradio_app.py;
                         off by default, on when ENABLE_DEMO=true)

The /api endpoints need an API key in the header "Authorization: Bearer <API key>"
(see api/auth.py): the /api/support endpoints SERVICE_API_KEY, the ingestion endpoints
SERVICE_ADMIN_API_KEY; /health is open.

Start it from the repo root with:  python main.py
API docs (to try the endpoints): http://127.0.0.1:8000/docs (press Authorize and paste the keys)
"""

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from ai_agents.graph.rag_graph import build_rag_graph
from api import health, ingestion, support
from api.auth import require_admin_key, require_service_key
from core import config
from core.clients import openai_client, postgres_pool, qdrant_client
from core.logging_setup import new_request_id, request_id_var, setup_logging
from db.support_requests import create_table

setup_logging()


@asynccontextmanager
async def lifespan(app):
    """Create shared resources at startup and clean them up at shutdown."""
    # The API keys of the /api endpoints (see api/auth.py). Checked first: without them the
    # app stops here, rather than run with endpoints that no key can open.
    config.require("SERVICE_API_KEY", "SERVICE_ADMIN_API_KEY")
    # One async client of each for the whole app (the RAG graph and the ingestion), so
    # one process serves many requests at once; missing settings stop the app at startup.
    app.state.openai_client = openai_client()
    app.state.qdrant_client = qdrant_client()
    # The RAG graph behind POST /api/support/answer, built once with the shared clients.
    app.state.rag_graph = build_rag_graph(app.state.openai_client, app.state.qdrant_client)
    # Postgres connection pool, used to save every question, its answer and its feedback (see db/).
    app.state.postgres_pool = postgres_pool()
    # Open the pool; startup fails if the database is not reachable within 10 s.
    await app.state.postgres_pool.open(wait=True, timeout=10)
    # Create the tables if they do not exist yet; existing data is kept.
    await create_table(app.state.postgres_pool)
    yield
    await app.state.openai_client.close()
    await app.state.qdrant_client.close()
    await app.state.postgres_pool.close()


# The sections of the API docs page, in the order they are shown.
tags_metadata = [
    {"name": "support"},
    {"name": "admin"},
    {"name": "system"},
]

app = FastAPI(title="User Support Assistant", lifespan=lifespan, openapi_tags=tags_metadata)


@app.middleware("http")
async def add_request_id(request, call_next):
    """Give each request an id: every log line it writes shows it (see core/logging_setup.py),
    and the response returns it in the X-Request-ID header, so a user's report can be
    matched to its log lines."""
    request_id = new_request_id()
    token = request_id_var.set(request_id)
    try:
        response = await call_next(request)
    finally:
        request_id_var.reset(token)
    response.headers["X-Request-ID"] = request_id
    return response


# /health stays open (the Kubernetes probes use it); the ingestion endpoints need the
# admin key, the /api/support endpoints the team's key (see api/auth.py).
app.include_router(health.router)
app.include_router(ingestion.router, prefix="/api", dependencies=[Depends(require_admin_key)])
app.include_router(support.router, prefix="/api", dependencies=[Depends(require_service_key)])

if config.ENABLE_DEMO:
    # Imported only here, so the API also runs where Gradio is not installed.
    import gradio as gr

    from demo.gradio_app import build_demo

    # Mounted on this app, so the demo runs in the same process and keeps its lifespan.
    app = gr.mount_gradio_app(app, build_demo(app), path="/demo")
