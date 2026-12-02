import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="eval-test-")
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_tmp}/test.db"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6399/0"
os.environ["JWT_SECRET"] = "test-secret"
os.environ["JWT_ISSUER"] = "test-issuer"
os.environ["ARTIFACTS_DIR"] = _tmp
os.environ["SEED_DEMO"] = "false"

import pytest
from fastapi.testclient import TestClient

from migrations.bootstrap import migrate
from src.config.settings import Session, engine
from src.constants.workflow import Role
from src.main import app
from src.models.account import Account
from src.utils.passwords import hash_password

PASSWORD = "Test-pass-2026"


@pytest.fixture(scope="session")
def client():
    migrate(engine)
    with Session.begin() as db:
        for role in Role:
            email = f"{role.value}@test.local"
            if db.get(Account, email) is None:
                db.add(Account(email=email, role=role.value, password_hash=hash_password(PASSWORD)))
    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="session")
def analyst(client):
    response = client.post("/api/auth/login", json={"email": "analyst@test.local", "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}
