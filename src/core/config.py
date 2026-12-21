"""Project settings, read from environment variables.

Locally they are loaded from .env at the repo root (or the file named by ENV_FILE).
In deployment, set them as real environment variables; those take precedence over the file.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(os.getenv("ENV_FILE", ROOT / ".env"))

# LLM / embedding API (OpenAI-compatible)
OPENLLM_API_KEY = os.getenv("OPENLLM_API_KEY")
OPENLLM_BASE_URL = os.getenv("OPENLLM_BASE_URL")
LLM_MODEL = os.getenv("LLM_MODEL")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL")
# Most requests one process sends to the LLM / embedding API at the same time while
# answering questions; more wait in the process, so the API is not overloaded
OPENLLM_MAX_CONCURRENCY = int(os.getenv("OPENLLM_MAX_CONCURRENCY", "20"))
# Let LLM_MODEL think (reason) before it answers. Off by default: with Qwen3 the thinking
# takes ~10 s before the first word of the answer; set LLM_ENABLE_THINKING=true in .env to try it
LLM_ENABLE_THINKING = os.getenv("LLM_ENABLE_THINKING", "false").lower() == "true"
# Log the full prompt sent to the LLM; set SHOW_PROMPT=true in .env for debugging
SHOW_PROMPT = os.getenv("SHOW_PROMPT", "false").lower() == "true"

# Qdrant
QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
# Collection of the Serve docs chunks: the Serve docs ingestion deploys to it, and the
# chat queries it
QDRANT_SERVE_GUIDE_COLLECTION = os.getenv("QDRANT_SERVE_GUIDE_COLLECTION")
# Collection of the history tickets chunks: the history tickets ingestion deploys to it,
# and the chat queries it
QDRANT_TICKETS_COLLECTION = os.getenv("QDRANT_TICKETS_COLLECTION")

# Postgres (chat history)
POSTGRES_HOST = os.getenv("POSTGRES_HOST")
POSTGRES_PORT = os.getenv("POSTGRES_PORT")
POSTGRES_USER = os.getenv("POSTGRES_USER")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD")
POSTGRES_DB = os.getenv("POSTGRES_DB")

# Web server (used by main.py at the repo root)
HOST = os.getenv("HOST")
PORT = os.getenv("PORT")
# Restart the server when code changes; set RELOAD=true in .env for development
RELOAD = os.getenv("RELOAD", "false").lower() == "true"
# Serve the Gradio demo page at /demo (see src/demo/gradio_app.py). Off by default, because
# the page has no login; set ENABLE_DEMO=true in .env for local use only
ENABLE_DEMO = os.getenv("ENABLE_DEMO", "false").lower() == "true"


def require(*names):
    """Raise if any of the named settings is not set, e.g. require("OPENLLM_API_KEY")."""
    missing = []
    for name in names:
        if not globals().get(name):
            missing.append(name)
    if missing:
        raise RuntimeError(f"missing settings: {', '.join(missing)} (set them in .env or the environment)")
