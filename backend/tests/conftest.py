"""Each suite uses its own database, so all can run at the same time:

    bash run_tests.sh
"""
import os
import sys

suite = next((s for s in ("api", "mcp", "agent") if any(f"tests/{s}" in a.replace("\\", "/") for a in sys.argv)), "unit")
os.environ["DATABASE_URL"] = f"postgresql+psycopg://genie:genie@127.0.0.1:55432/test_{suite}"
os.environ["EVAL_TOKENS_PER_MINUTE"] = "100000"
os.environ["LLM_API_KEY"] = "test"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api import accounts, chat, group  # noqa: E402
from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

for limit in (accounts.login_limit, group.join_limit, chat.chat_limit):
    limit.per_minute = 100_000


@pytest.fixture(scope="session")
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def new_user(client):
    """Create a fresh user and return their auth headers."""
    def make(diet="nonveg", allergens=(), city="Bengaluru", budget=None):
        r = client.post("/api/eval/token", json={
            "diet": diet, "allergens": list(allergens), "city": city, "budget": budget})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}
    return make
