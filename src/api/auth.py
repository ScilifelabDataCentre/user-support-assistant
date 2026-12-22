"""API key checks for the /api endpoints.

Two keys, both sent in the header "Authorization: Bearer <key>":
  SERVICE_API_KEY        /api/support/...; shared with the team (browser extension)
  SERVICE_ADMIN_API_KEY  POST /api/ingestion/...; only for the admins, so the team's key
                         cannot change the knowledge base
Without the right key the answer is 401 Unauthorized. GET /health stays open (the
Kubernetes probes use it).

On the API docs page (/docs), press Authorize (top right): it has one box per key
(ServiceApiKey, AdminApiKey). Paste the keys you have; each endpoint then sends its
own key, until the page is reloaded.

Steps:
  1. Read the key from the Authorization header (each HTTPBearer scheme also adds its
     box to the Authorize dialog of /docs)
  2. Compare it with the key of the endpoint; 401 Unauthorized if it is missing or wrong
"""

import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from core import config

# Step 1: Read the key from the Authorization header.
# auto_error=False: a missing header comes here as None, so it gets the same
# 401 Unauthorized as a wrong key (FastAPI's own error would be 403 Forbidden).
# scheme_name: the name of the key's box in the Authorize dialog of /docs.
service_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="ServiceApiKey",
    description="SERVICE_API_KEY: for the /api/support endpoints.",
)
admin_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="AdminApiKey",
    description="SERVICE_ADMIN_API_KEY: for the ingestion endpoints.",
)


def check_key(credentials, right_key):
    """Step 2: raise 401 Unauthorized unless the request sent right_key."""
    if credentials is None:
        sent_key = ""
    else:
        sent_key = credentials.credentials

    # compare_digest takes the same time however much of the key matches, so the time
    # of the answer does not tell an attacker how close a guess is
    key_is_right = secrets.compare_digest(sent_key.encode(), right_key.encode())
    if not key_is_right:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Missing or wrong API key: send it in the header 'Authorization: Bearer <API key>'.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def require_service_key(credentials: HTTPAuthorizationCredentials | None = Depends(service_scheme)):
    """Dependency of the /api/support endpoints: the request must send SERVICE_API_KEY."""
    check_key(credentials, config.SERVICE_API_KEY)


def require_admin_key(credentials: HTTPAuthorizationCredentials | None = Depends(admin_scheme)):
    """Dependency of the ingestion endpoints: the request must send SERVICE_ADMIN_API_KEY."""
    check_key(credentials, config.SERVICE_ADMIN_API_KEY)
