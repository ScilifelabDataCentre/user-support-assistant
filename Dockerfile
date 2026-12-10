# Image for the User Support Assistant service (FastAPI, started by main.py).
#
# Build:  docker build -t user-support-assistant .
# Run:    docker run --env-file .env -p 8000:8000 user-support-assistant
#
# Steps:
#   1. Start from a small official Python image
#   2. Install the Python dependencies (as root, into the system site-packages)
#   3. Copy the application code (owned by root, so the app cannot change it)
#   4. Create an unprivileged user and switch to it
#   5. Start the service

# Step 1: Start from a small official Python image
FROM python:3.12-slim

# Print logs straight away, and do not write .pyc files (the app user cannot write to /app)
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Step 2: Install the Python dependencies (as root, into the system site-packages)
# Copied before the code, so Docker reuses this layer when only the code changes
COPY requirements.txt .
RUN pip install -r requirements.txt

# Step 3: Copy the application code (owned by root, so the app cannot change it)
COPY main.py .
COPY src/ src/

# Step 4: Create an unprivileged user and switch to it
# Fixed UID/GID, so file permissions on mounted volumes are predictable
RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --create-home --shell /usr/sbin/nologin appuser
USER appuser

# Step 5: Start the service
# Defaults for running in a container; secrets and the other settings come from the
# environment at run time (--env-file .env or docker compose), never from the image
ENV HOST=0.0.0.0 \
    PORT=8000 \
    RELOAD=false
EXPOSE 8000
CMD ["python", "main.py"]
