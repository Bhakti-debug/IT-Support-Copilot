"""
test_tools.py — Unit tests for all four LangChain tools
==========================================================
These tests do NOT call the real Gemini API — they test the tool logic directly.

HOW TO RUN:
    pytest tests/test_tools.py -v
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# ---------------------------------------------------------------------------
# Temp directory for ticket files during tests
# ---------------------------------------------------------------------------
# We use a directory inside the project instead of pytest's tmp_path because
# some Windows machines deny access to AppData\Local\Temp\pytest-of-<user>.
_TEST_TEMP_DIR = Path(__file__).parent.parent / ".test_tmp"


@pytest.fixture(autouse=True)
def use_temp_tickets(monkeypatch):
    """
    Redirect TICKETS_PATH to a temporary file inside the project for every test.
    This prevents tests from writing to or reading from data/tickets.json.
    """
    _TEST_TEMP_DIR.mkdir(exist_ok=True)
    temp_tickets = _TEST_TEMP_DIR / "test_tickets.json"

    # Remove any stale file from a previous test run.
    if temp_tickets.exists():
        temp_tickets.unlink()

    # Patch in both locations where TICKETS_PATH is used.
    import app.config as cfg
    monkeypatch.setattr(cfg, "TICKETS_PATH", temp_tickets)
    monkeypatch.setattr("app.tools.TICKETS_PATH", temp_tickets)

    yield

    # Clean up after the test.
    if temp_tickets.exists():
        temp_tickets.unlink()


# ---------------------------------------------------------------------------
# test_search_kb
# ---------------------------------------------------------------------------

class TestSearchKb:
    """Tests for the search_kb tool."""

    def test_vpn_query_returns_vpn_article(self):
        """
        Searching for 'VPN not working' should return the VPN article.
        We test with keyword search (no API key needed) since the FAISS
        index is not built in test mode.
        """
        from app.tools import search_kb

        # LangChain @tool wraps the function; call it using .invoke()
        result: str = search_kb.invoke({"query": "VPN not working"})

        assert isinstance(result, str)
        assert "VPN" in result or "vpn" in result.lower()

    def test_search_returns_string(self):
        """search_kb always returns a string (never raises)."""
        from app.tools import search_kb

        result = search_kb.invoke({"query": "random gibberish xyz123"})
        assert isinstance(result, str)

    def test_password_query_returns_relevant_article(self):
        """'forgot password' should surface the Password Reset article."""
        from app.tools import search_kb

        result = search_kb.invoke({"query": "forgot my password"})
        assert isinstance(result, str)
        assert "password" in result.lower()


# ---------------------------------------------------------------------------
# test_create_ticket
# ---------------------------------------------------------------------------

class TestCreateTicket:
    """Tests for the create_ticket tool."""

    def test_creates_ticket_file(self):
        """create_ticket should write a ticket to the temp tickets file."""
        from app.tools import create_ticket
        import app.tools as tools_module

        result: str = create_ticket.invoke({
            "summary": "VPN not connecting after password change",
            "priority": "high",
            "category": "Network",
        })

        assert "INC" in result
        assert "Ticket created successfully" in result

        # Verify the file was actually written.
        tickets_path = tools_module.TICKETS_PATH
        assert tickets_path.exists()

        with open(tickets_path) as f:
            tickets = json.load(f)

        assert len(tickets) == 1
        assert tickets[0]["status"] == "Open"
        assert tickets[0]["priority"] == "high"

    def test_ticket_id_format(self):
        """Ticket ID should match pattern INC + 7 digits."""
        import re
        from app.tools import create_ticket

        result = create_ticket.invoke({
            "summary": "Test ticket",
            "priority": "low",
            "category": "Software",
        })

        match = re.search(r"INC\d{7}", result)
        assert match is not None, f"Expected INC + 7 digits in: {result}"

    def test_invalid_priority_returns_error_string(self):
        """
        Invalid priority should NOT raise an exception.
        It must return an error string so the LLM can handle it gracefully.
        """
        from app.tools import create_ticket

        result = create_ticket.invoke({
            "summary": "Some issue",
            "priority": "urgent",   # not a valid priority
            "category": "Hardware",
        })

        # Should return an error string, not raise
        assert isinstance(result, str)
        assert "Invalid priority" in result or "Error" in result

    def test_multiple_tickets_accumulate(self):
        """Creating two tickets should result in two entries."""
        from app.tools import create_ticket
        import app.tools as tools_module

        create_ticket.invoke({"summary": "Issue 1", "priority": "low", "category": "Software"})
        create_ticket.invoke({"summary": "Issue 2", "priority": "medium", "category": "Hardware"})

        with open(tools_module.TICKETS_PATH) as f:
            tickets = json.load(f)

        assert len(tickets) == 2


# ---------------------------------------------------------------------------
# test_check_device_status
# ---------------------------------------------------------------------------

class TestCheckDeviceStatus:
    """Tests for the check_device_status tool."""

    def test_returns_string(self):
        """check_device_status always returns a string."""
        from app.tools import check_device_status

        result = check_device_status.invoke({"device_id": "laptop-001"})
        assert isinstance(result, str)

    def test_deterministic_per_device_id(self):
        """
        The same device_id must return the same result every time.
        This is critical for test stability — no randomness allowed.
        """
        from app.tools import check_device_status

        result1 = check_device_status.invoke({"device_id": "laptop-001"})
        result2 = check_device_status.invoke({"device_id": "laptop-001"})
        assert result1 == result2

    def test_different_ids_may_differ(self):
        """Different device_ids can produce different results. Both must be valid strings."""
        from app.tools import check_device_status

        result_a = check_device_status.invoke({"device_id": "device-aaa"})
        result_b = check_device_status.invoke({"device_id": "device-bbb"})
        assert len(result_a) > 0
        assert len(result_b) > 0

    def test_contains_expected_fields(self):
        """Result should mention CPU, Disk, and Health fields."""
        from app.tools import check_device_status

        result = check_device_status.invoke({"device_id": "test-device"})
        assert "CPU" in result
        assert "Disk" in result
        assert "Health" in result


# ---------------------------------------------------------------------------
# test_escalate_to_human
# ---------------------------------------------------------------------------

class TestEscalateToHuman:
    """Tests for the escalate_to_human tool."""

    def test_returns_confirmation(self):
        """escalate_to_human should return a human-readable confirmation."""
        from app.tools import escalate_to_human

        result = escalate_to_human.invoke({
            "reason": "Security incident — user clicked phishing link",
            "ticket_id": "INC1234567",
        })
        assert isinstance(result, str)
        assert "escalated" in result.lower() or "agent" in result.lower()

    def test_works_without_ticket_id(self):
        """ticket_id is optional — escalation should work without it."""
        from app.tools import escalate_to_human

        result = escalate_to_human.invoke({
            "reason": "User is frustrated",
        })
        assert isinstance(result, str)
        assert len(result) > 0
