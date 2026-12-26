import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-hs256"

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def _login(client, email, password="Passw0rd!x"):
    r = client.post("/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def staff(client):
    """Bootstrap admin, then create one user per role. Returns auth headers by role."""
    pw = "Passw0rd!x"
    r = client.post("/auth/register", json={"email": "admin@h.org", "full_name": "Admin", "password": pw,
                                             "role": "doctor"})  # first user is forced to admin
    assert r.status_code == 201 and r.json()["role"] == "admin"
    headers = {"admin": _login(client, "admin@h.org")}
    for role in ("doctor", "nurse", "receptionist", "pharmacist", "lab_tech"):
        r = client.post("/auth/register", headers=headers["admin"],
                        json={"email": f"{role}@h.org", "full_name": role.title(), "password": pw, "role": role})
        assert r.status_code == 201, r.text
        headers[role] = _login(client, f"{role}@h.org")
    return headers
