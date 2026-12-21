import os

import pytest
from fastapi.testclient import TestClient

os.environ["APP_ENV"] = "test"
os.environ["SESSION_STORE"] = "memory"
os.environ["GEMINI_PROVIDER"] = "mock"
os.environ["PUBSUB_ENABLED"] = "false"
os.environ["NEGOTIATION_SIGNING_KEY"] = "test-signing-key"
os.environ["NEGOTIATION_API_TOKEN"] = ""

from app.config import clear_settings_cache
from app.main import app


@pytest.fixture
def client():
    clear_settings_cache()
    with TestClient(app) as test_client:
        yield test_client
