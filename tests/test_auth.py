"""Tests for the API key checks (api/auth.py): each endpoint lets in only its own key.

A small app with one endpoint per key stands in for the real one, so the tests need
no database, Qdrant or LLM.
"""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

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
