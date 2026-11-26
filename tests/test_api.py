"""
test_api.py — Integration tests for the FastAPI endpoints
===========================================================
These tests use FastAPI's TestClient to send HTTP requests without a server.

The LLM and KB index are MOCKED so tests work without a GOOGLE_API_KEY.

KEY DESIGN NOTE:
  app/agent.py now builds the LangGraph graph lazily (on first run_agent call),
  so importing app.main no longer triggers Google auth.  We still mock
  run_agent and build_index to keep tests fast and hermetic.

HOW TO RUN:
    pytest tests/test_api.py -v
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# ---------------------------------------------------------------------------
# Mock values
# ---------------------------------------------------------------------------

MOCK_AGENT_RESULT = {
    "reply": "I found an article about VPN issues. Try restarting the VPN client.",
    "ticket_id": None,
    "escalated": False,
    "tools_used": ["search_kb"],
}

_TEST_TEMP_DIR = Path(__file__).parent.parent / ".test_tmp"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def client(monkeypatch):
    """
    Creates a TestClient with the LLM and KB mocked out.

    WHY mock here?
      run_agent calls the Gemini API — slow and requires a real key.
      build_index calls the embedding API at startup — same issue.
      By replacing both with simple mocks, tests are fast and keyless.
    """
    # Mock run_agent to return a fixed result instantly.
    async def mock_run_agent(message: str, thread_id: str, device_id=None):
        return MOCK_AGENT_RESULT

    # Mock build_index to do nothing (skip FAISS/embedding at startup).
    mock_build_index = lambda: None

    monkeypatch.setattr("app.main.run_agent", mock_run_agent)
    monkeypatch.setattr("app.kb.build_index", mock_build_index)

    # Also reset the agent graph so it won't be accidentally built.
    import app.agent as agent_module
    monkeypatch.setattr(agent_module, "_graph", None)

    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


@pytest.fixture
def tickets_path(monkeypatch):
    """Redirect TICKETS_PATH to a local temp file."""
    _TEST_TEMP_DIR.mkdir(exist_ok=True)
    path = _TEST_TEMP_DIR / "api_test_tickets.json"
    if path.exists():
        path.unlink()

    import app.config as cfg
    monkeypatch.setattr(cfg, "TICKETS_PATH", path)
    monkeypatch.setattr("app.main.TICKETS_PATH", path)
    yield path

    if path.exists():
        path.unlink()


# ---------------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------------

class TestHealth:
    def test_health_returns_200(self, client):
        response = client.get("/health")
        assert response.status_code == 200

    def test_health_response_shape(self, client):
        response = client.get("/health")
        data = response.json()
        assert "status" in data
        assert data["status"] == "ok"
        assert "model" in data


# ---------------------------------------------------------------------------
# POST /chat
# ---------------------------------------------------------------------------

class TestChat:
    def test_valid_chat_request_returns_200(self, client):
        response = client.post("/chat", json={
            "thread_id": "test-thread-001",
            "message": "My VPN is not connecting",
        })
        assert response.status_code == 200

    def test_response_has_expected_fields(self, client):
        response = client.post("/chat", json={
            "thread_id": "test-thread-002",
            "message": "My VPN is not connecting",
        })
        data = response.json()
        assert "reply" in data
        assert "ticket_id" in data
        assert "escalated" in data
        assert "tools_used" in data
        assert "thread_id" in data

    def test_thread_id_echoed_back(self, client):
        response = client.post("/chat", json={
            "thread_id": "my-unique-thread",
            "message": "Help with printer setup",
        })
        assert response.json()["thread_id"] == "my-unique-thread"

    def test_empty_message_returns_422(self, client):
        """
        Empty message → HTTP 422 Unprocessable Entity.
        Pydantic's min_length=1 validator handles this automatically.
        """
        response = client.post("/chat", json={
            "thread_id": "test-thread-003",
            "message": "",
        })
        assert response.status_code == 422

    def test_blank_message_returns_422(self, client):
        """Whitespace-only message is also rejected (custom validator)."""
        response = client.post("/chat", json={
            "thread_id": "test-thread-004",
            "message": "   ",
        })
        assert response.status_code == 422

    def test_missing_thread_id_returns_422(self, client):
        response = client.post("/chat", json={"message": "My laptop is slow"})
        assert response.status_code == 422

    def test_optional_device_id_accepted(self, client):
        response = client.post("/chat", json={
            "thread_id": "test-thread-005",
            "message": "Check my laptop",
            "device_id": "laptop-001",
        })
        assert response.status_code == 200

    def test_tools_used_is_list(self, client):
        response = client.post("/chat", json={
            "thread_id": "test-thread-006",
            "message": "Hello",
        })
        assert isinstance(response.json()["tools_used"], list)


# ---------------------------------------------------------------------------
# GET /tickets
# ---------------------------------------------------------------------------

class TestTickets:
    def test_tickets_returns_200_and_list(self, client, tickets_path):
        """GET /tickets returns 200 and a list (empty when no tickets exist)."""
        response = client.get("/tickets")
        assert response.status_code == 200
        assert isinstance(response.json(), list)


# ---------------------------------------------------------------------------
# POST /webhook/teams
# ---------------------------------------------------------------------------

class TestTeamsWebhook:
    def test_valid_teams_activity(self, client):
        """A valid Teams message activity should return an Adaptive Card."""
        response = client.post("/webhook/teams", json={
            "type": "message",
            "text": "My Outlook is not syncing",
            "from": {"id": "user-123"},
            "conversation": {"id": "conv-abc"},
        })
        assert response.status_code == 200
        data = response.json()
        assert "attachments" in data or "type" in data

    def test_non_message_activity_is_ignored(self, client):
        """Non-message activity types should be ignored gracefully."""
        response = client.post("/webhook/teams", json={
            "type": "conversationUpdate",
            "text": "",
            "from": {"id": "user-999"},
            "conversation": {"id": "conv-xyz"},
        })
        assert response.status_code == 200
        data = response.json()
        assert data.get("status") == "ignored"


# ---------------------------------------------------------------------------
# Upstream Gemini Error Mapping (429 / 503)
# ---------------------------------------------------------------------------

class TestUpstreamErrors:
    def test_chat_returns_429_on_gemini_rate_limit(self, client, monkeypatch):
        """GoogleRateLimitError in run_agent should map to HTTP 429."""
        from langchain_google_genai.chat_models import GoogleRateLimitError

        async def mock_rate_limited(message: str, thread_id: str, device_id=None):
            raise GoogleRateLimitError("429 RESOURCE_EXHAUSTED: Free tier quota exceeded")

        monkeypatch.setattr("app.main.run_agent", mock_rate_limited)
        response = client.post("/chat", json={
            "thread_id": "err-429",
            "message": "My VPN is not connecting",
        })
        assert response.status_code == 429
        assert "rate limit" in response.json()["detail"].lower()

    def test_teams_webhook_returns_503_on_gemini_unavailable(self, client, monkeypatch):
        """ServerError 503 in run_agent should map to HTTP 503 on /webhook/teams too."""
        from google.genai.errors import ServerError

        async def mock_unavailable(message: str, thread_id: str, device_id=None):
            raise ServerError(
                503,
                {"error": {"code": 503, "message": "Model experiencing high demand", "status": "UNAVAILABLE"}},
                None,
            )

        monkeypatch.setattr("app.main.run_agent", mock_unavailable)
        response = client.post("/webhook/teams", json={
            "type": "message",
            "text": "My VPN is not connecting",
            "from": {"id": "user-123"},
            "conversation": {"id": "conv-503"},
        })
        assert response.status_code == 503
        assert "unavailable" in response.json()["detail"].lower()
