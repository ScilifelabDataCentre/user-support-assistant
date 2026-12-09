"""Project settings, read from environment variables.

Locally they are loaded from .env at the repo root (or the file named by ENV_FILE);
real environment variables take precedence over the file.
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
# Max requests one process sends to the LLM / embedding API at once
OPENLLM_MAX_CONCURRENCY = int(os.getenv("OPENLLM_MAX_CONCURRENCY", "20"))
# Log the full prompts (debugging only)
SHOW_PROMPT = os.getenv("SHOW_PROMPT", "false").lower() == "true"

# Qdrant
QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
QDRANT_SERVE_GUIDE_COLLECTION = os.getenv("QDRANT_SERVE_GUIDE_COLLECTION")
QDRANT_TICKETS_COLLECTION = os.getenv("QDRANT_TICKETS_COLLECTION")

# Postgres (request history)
POSTGRES_HOST = os.getenv("POSTGRES_HOST")
POSTGRES_PORT = os.getenv("POSTGRES_PORT")
POSTGRES_USER = os.getenv("POSTGRES_USER")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD")
POSTGRES_DB = os.getenv("POSTGRES_DB")

# API keys of the /api endpoints (see api/auth.py)
SERVICE_API_KEY = os.getenv("SERVICE_API_KEY")  # POST /api/user-support (the team)
SERVICE_ADMIN_API_KEY = os.getenv("SERVICE_ADMIN_API_KEY")  # /api/ingestion/... (admins)

# Web server (used by main.py)
HOST = os.getenv("HOST")
PORT = os.getenv("PORT")
RELOAD = os.getenv("RELOAD", "false").lower() == "true"  # restart on code changes (development)
ENABLE_DEMO = os.getenv("ENABLE_DEMO", "true").lower() == "true"  # Gradio demo page at /demo


def require(*names):
    """Raise if any of the named settings is not set, e.g. require("OPENLLM_API_KEY")."""
    missing = []
    for name in names:
        if not globals().get(name):
            missing.append(name)
    if missing:
        raise RuntimeError(f"missing settings: {', '.join(missing)} (set them in .env or the environment)")
