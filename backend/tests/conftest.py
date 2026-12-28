import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="lakeforge-test-")
os.environ["LF_DATA_DIR"] = _tmp
os.environ["LF_SCHEDULER"] = "0"
os.environ["LF_SEED_DEMO"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

PASSWORD = "lakeforge123"


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def _login(client, email):
    r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def admin(client):
    return _login(client, "admin@lakeforge.dev")


@pytest.fixture(scope="session")
def engineer(client):
    return _login(client, "engenharia@lakeforge.dev")


@pytest.fixture(scope="session")
def analyst(client):
    return _login(client, "analista@lakeforge.dev")
