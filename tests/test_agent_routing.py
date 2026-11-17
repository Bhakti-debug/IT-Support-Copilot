"""
test_agent_routing.py — Tests that the agent routes to the correct tools
=========================================================================
We mock the LLM's response to include specific tool_calls, then verify
the agent dispatches them correctly through the LangGraph graph.

WHY mock the LLM?
  We want to test the graph routing logic (nodes and edges), not the LLM's
  ability to understand a prompt.  By injecting a fake LLM response that
  contains a known tool_call, we can confirm the graph handles it correctly.

KEY DESIGN:
  app/agent.py builds the graph LAZILY (on first call to run_agent).
  So we can patch ChatGoogleGenerativeAI, then call reset_graph() to force
  a rebuild with the patched LLM — this is clean and reliable.

HOW TO RUN:
    pytest tests/test_agent_routing.py -v
"""

from __future__ import annotations

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ---------------------------------------------------------------------------
# Helpers to build fake LLM responses
# ---------------------------------------------------------------------------

def _make_tool_call_message(tool_name: str, tool_args: dict):
    """
    Creates a fake AIMessage that looks like the LLM decided to call a tool.
    LangChain's ToolNode reads 'tool_calls' from the last AIMessage.
    """
    from langchain_core.messages import AIMessage

    tool_call = {
        "id": f"call_{tool_name}_001",
        "name": tool_name,
        "args": tool_args,
        "type": "tool_call",
    }
    return AIMessage(content="", tool_calls=[tool_call])


def _make_final_message(content: str):
    """Creates a plain AIMessage (no tool_calls) — signals the end of the loop."""
    from langchain_core.messages import AIMessage
    return AIMessage(content=content)


def _make_mock_llm(responses: list):
    """
    Builds a mock LLM object whose .invoke() cycles through the given responses.
    bind_tools() on the mock returns itself (so llm.bind_tools(...).invoke() works).
    """
    call_iter = iter(responses)

    def mock_invoke(messages):
        return next(call_iter)

    mock_llm = MagicMock()
    # bind_tools returns a runnable; we make it also have an invoke method.
    bound = MagicMock()
    bound.invoke = mock_invoke
    mock_llm.bind_tools.return_value = bound
    return mock_llm


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestAgentRouting:
    """
    Tests that the agent calls the right tool for given user messages.
    The LLM is replaced with a mock that returns scripted responses.
    """

    async def test_vpn_message_triggers_search_kb(self, monkeypatch):
        """
        'my VPN is not connecting' → agent should call search_kb.

        Mock strategy:
          1st LLM call → tool_call for search_kb
          2nd LLM call → plain reply (end of loop)
        """
        import app.agent as agent_module

        # Force keyword fallback in KB (no embeddings needed).
        monkeypatch.setattr("app.kb._vector_store", None)

        responses = [
            _make_tool_call_message("search_kb", {"query": "VPN not connecting"}),
            _make_final_message("Try restarting the VPN client."),
        ]
        mock_llm = _make_mock_llm(responses)

        with patch("app.agent.ChatGoogleGenerativeAI", return_value=mock_llm):
            # Reset so the graph is rebuilt with our mock LLM.
            agent_module.reset_graph()

            result = await agent_module.run_agent(
                message="my VPN is not connecting",
                thread_id="routing-test-vpn",
            )

            # Clean up for other tests.
            agent_module.reset_graph()

        assert "search_kb" in result["tools_used"], (
            f"Expected search_kb in tools_used, got: {result['tools_used']}"
        )

    async def test_security_incident_triggers_escalation(self, monkeypatch):
        """
        A phishing/security incident message → escalate_to_human should be called.
        """
        import app.agent as agent_module

        monkeypatch.setattr("app.kb._vector_store", None)

        responses = [
            _make_tool_call_message(
                "escalate_to_human",
                {"reason": "Security incident: user clicked phishing link"},
            ),
            _make_final_message("Your case has been escalated to our security team."),
        ]
        mock_llm = _make_mock_llm(responses)

        with patch("app.agent.ChatGoogleGenerativeAI", return_value=mock_llm):
            agent_module.reset_graph()

            result = await agent_module.run_agent(
                message="I clicked a suspicious link in an email",
                thread_id="routing-test-phishing",
            )

            agent_module.reset_graph()

        assert result["escalated"] is True

    async def test_device_id_triggers_check_device_status(self, monkeypatch):
        """
        When a device_id is provided → check_device_status should be called.
        """
        import app.agent as agent_module

        monkeypatch.setattr("app.kb._vector_store", None)

        responses = [
            _make_tool_call_message(
                "check_device_status",
                {"device_id": "laptop-001"},
            ),
            _make_final_message("Your device shows high CPU usage."),
        ]
        mock_llm = _make_mock_llm(responses)

        with patch("app.agent.ChatGoogleGenerativeAI", return_value=mock_llm):
            agent_module.reset_graph()

            result = await agent_module.run_agent(
                message="My computer is running very slow",
                thread_id="routing-test-device",
                device_id="laptop-001",
            )

            agent_module.reset_graph()

        assert "check_device_status" in result["tools_used"]
