"""Tests for the API key checks (api/auth.py): each endpoint lets in only its own key.

A small app with one endpoint per key stands in for the real one, so the tests need
no database, Qdrant or LLM. GET /api/support/auth-check is tested on the real support
router, with its key check as app.py adds it (the endpoint needs neither).
"""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from api import support
from api.auth import require_admin_key, require_service_key
from core import config

SERVICE_KEY = "test-service-key"
ADMIN_KEY = "test-admin-key"

app = FastAPI()


@app.get("/service", dependencies=[Depends(require_service_key)])
def service():
    return {"status": "ok"}


@app.get("/admin", dependencies=[Depends(require_admin_key)])
def admin():
    return {"status": "ok"}


client = TestClient(app)

# The support router with its key check, as app.py includes it
support_app = FastAPI()
support_app.include_router(support.router, prefix="/api", dependencies=[Depends(require_service_key)])
support_client = TestClient(support_app)


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setattr(config, "SERVICE_API_KEY", SERVICE_KEY)
    monkeypatch.setattr(config, "SERVICE_ADMIN_API_KEY", ADMIN_KEY)


def test_service_key_opens_service_endpoint():
    response = client.get("/service", headers={"Authorization": f"Bearer {SERVICE_KEY}"})
    assert response.status_code == 200


def test_admin_key_opens_admin_endpoint():
    response = client.get("/admin", headers={"Authorization": f"Bearer {ADMIN_KEY}"})
    assert response.status_code == 200


def test_service_key_does_not_open_admin_endpoint():
    response = client.get("/admin", headers={"Authorization": f"Bearer {SERVICE_KEY}"})
    assert response.status_code == 401


def test_wrong_key_gets_401():
    response = client.get("/service", headers={"Authorization": "Bearer wrong-key"})
    assert response.status_code == 401


def test_no_key_gets_401():
    response = client.get("/service")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_key_without_bearer_gets_401():
    response = client.get("/service", headers={"Authorization": SERVICE_KEY})
    assert response.status_code == 401


def test_auth_check_with_service_key_is_204():
    response = support_client.get("/api/support/auth-check", headers={"Authorization": f"Bearer {SERVICE_KEY}"})
    assert response.status_code == 204


def test_auth_check_with_wrong_key_is_401():
    response = support_client.get("/api/support/auth-check", headers={"Authorization": "Bearer wrong-key"})
    assert response.status_code == 401


def test_auth_check_with_admin_key_is_401():
    response = support_client.get("/api/support/auth-check", headers={"Authorization": f"Bearer {ADMIN_KEY}"})
    assert response.status_code == 401
