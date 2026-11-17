"""
tools.py — LangChain tools for the IT Support agent
======================================================
Each function is decorated with @tool.  LangChain uses the function's
docstring as the tool description that gets sent to the LLM, so the
LLM can decide WHEN to call each tool.

Rules followed here:
  - Every tool has a clear, specific docstring (the LLM reads this).
  - Every tool has try/except and returns an error string instead of raising —
    this prevents a tool failure from crashing the whole agent loop.
  - Tools are pure Python functions; they do NOT import agent.py (no circular deps).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timezone

from langchain_core.tools import tool

from app.config import TICKETS_PATH
import app.kb as kb

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Tool 1 — search_kb
# ---------------------------------------------------------------------------

@tool
def search_kb(query: str) -> str:
    """
    Search the IT knowledge base for articles relevant to the user's issue.

    Use this tool FIRST whenever the user describes a technical problem.
    The tool returns the top matching articles with their content.
    Always try this before suggesting solutions or creating a ticket.

    Args:
        query: A short description of the user's problem (e.g., 'VPN not connecting').

    Returns:
        A formatted string listing the top matching articles and their content.
    """
    try:
        results = kb.retrieve(query, top_k=3)

        if not results:
            return "No relevant articles found in the knowledge base."

        # Format results into a readable string for the LLM to use.
        lines = [f"Found {len(results)} relevant article(s):\n"]
        for i, r in enumerate(results, start=1):
            article = r["article"]
            score = r["score"]
            lines.append(f"--- Article {i} (relevance: {score:.2f}) ---")
            lines.append(f"Title: {article.title}")
            lines.append(f"Content: {article.content}")
            lines.append("")  # blank line between articles

        return "\n".join(lines)

    except Exception as exc:
        logger.error("tool_error: search_kb failed: %s", exc)
        return f"Error searching knowledge base: {exc}"


# ---------------------------------------------------------------------------
# Tool 2 — create_ticket
# ---------------------------------------------------------------------------

@tool
def create_ticket(summary: str, priority: str, category: str) -> str:
    """
    Create a new IT support ticket for an unresolved issue.

    Use this tool when:
      - The knowledge base articles did not resolve the user's problem.
      - The user explicitly asks to log a ticket.
      - The issue requires hands-on IT intervention.

    Args:
        summary: A one-sentence description of the issue.
        priority: Urgency level. MUST be one of: low, medium, high, critical.
        category: Type of issue (e.g., 'Network', 'Hardware', 'Software', 'Security').

    Returns:
        A confirmation string with the new ticket ID.
    """
    # Validate priority before writing anything.
    valid_priorities = {"low", "medium", "high", "critical"}
    if priority.lower() not in valid_priorities:
        return (
            f"Error: Invalid priority '{priority}'. "
            f"Must be one of: {', '.join(sorted(valid_priorities))}."
        )

    try:
        # Generate a ticket ID in the style of ServiceNow: INC + 7 digits.
        # We use a random UUID's integer to get a large number.
        ticket_number = uuid.uuid4().int % 9_000_000 + 1_000_000
        ticket_id = f"INC{ticket_number}"

        ticket = {
            "ticket_id": ticket_id,
            "summary": summary,
            "priority": priority.lower(),
            "category": category,
            "status": "Open",
            "created_at": datetime.now(timezone.utc).isoformat(),  # timezone-aware
        }

        # Load existing tickets (or start a fresh list).
        tickets: list[dict] = []
        if TICKETS_PATH.exists():
            with open(TICKETS_PATH, encoding="utf-8") as f:
                tickets = json.load(f)

        tickets.append(ticket)

        # Ensure the data directory exists.
        os.makedirs(TICKETS_PATH.parent, exist_ok=True)

        # Write updated list back to disk.
        with open(TICKETS_PATH, "w", encoding="utf-8") as f:
            json.dump(tickets, f, indent=2)

        logger.info("tool: Ticket %s created (priority=%s).", ticket_id, priority)
        return (
            f"Ticket created successfully!\n"
            f"  Ticket ID : {ticket_id}\n"
            f"  Priority  : {priority}\n"
            f"  Category  : {category}\n"
            f"  Status    : Open\n"
            f"  Summary   : {summary}"
        )

    except Exception as exc:
        logger.error("tool_error: create_ticket failed: %s", exc)
        return f"Error creating ticket: {exc}"


# ---------------------------------------------------------------------------
# Tool 3 — check_device_status
# ---------------------------------------------------------------------------

# Fixed pool of diagnostic states.  We pick deterministically by hashing the
# device_id so the same device_id always returns the same result — this makes
# tests stable without any mocking.
_DEVICE_STATES = [
    {"cpu_percent": 12, "disk_percent": 45, "last_patch_date": "2024-10-01", "vpn_connected": True,  "health": "healthy"},
    {"cpu_percent": 78, "disk_percent": 82, "last_patch_date": "2024-07-15", "vpn_connected": False, "health": "degraded"},
    {"cpu_percent": 95, "disk_percent": 97, "last_patch_date": "2023-11-30", "vpn_connected": False, "health": "critical"},
    {"cpu_percent": 34, "disk_percent": 61, "last_patch_date": "2024-09-20", "vpn_connected": True,  "health": "healthy"},
    {"cpu_percent": 55, "disk_percent": 70, "last_patch_date": "2024-08-05", "vpn_connected": True,  "health": "degraded"},
]


@tool
def check_device_status(device_id: str) -> str:
    """
    Retrieve mock hardware diagnostics for a specific device.

    Use this tool when the user mentions a device ID (e.g., 'laptop-001',
    'desktop-HR03') or when device health may be relevant to the issue.

    Args:
        device_id: The unique identifier for the device (e.g., 'laptop-001').

    Returns:
        A string with CPU usage, disk usage, last patch date, VPN status, and health.
    """
    try:
        # Hash the device_id to get a consistent index into _DEVICE_STATES.
        # md5 is fast and we don't need cryptographic security here.
        hash_int = int(hashlib.md5(device_id.encode()).hexdigest(), 16)
        state = _DEVICE_STATES[hash_int % len(_DEVICE_STATES)]

        health_emoji = {"healthy": "✅", "degraded": "⚠️", "critical": "🔴"}.get(
            state["health"], "❓"
        )

        return (
            f"Device Status for '{device_id}':\n"
            f"  Health        : {health_emoji} {state['health'].upper()}\n"
            f"  CPU Usage     : {state['cpu_percent']}%\n"
            f"  Disk Usage    : {state['disk_percent']}%\n"
            f"  Last Patched  : {state['last_patch_date']}\n"
            f"  VPN Connected : {'Yes' if state['vpn_connected'] else 'No'}"
        )

    except Exception as exc:
        logger.error("tool_error: check_device_status failed: %s", exc)
        return f"Error checking device status: {exc}"


# ---------------------------------------------------------------------------
# Tool 4 — escalate_to_human
# ---------------------------------------------------------------------------

@tool
def escalate_to_human(reason: str, ticket_id: str | None = None) -> str:
    """
    Escalate the conversation to a human IT support agent.

    Use this tool when:
      - The issue is a security incident (phishing, malware, account compromise).
      - The user is frustrated or has asked for a human multiple times.
      - The same problem has been unresolved after checking the KB and creating a ticket.
      - The required action is beyond what automated support can handle.

    Args:
        reason: A short explanation of why escalation is needed.
        ticket_id: Optional existing ticket ID to attach the escalation to.

    Returns:
        A confirmation message to show the user.
    """
    try:
        ticket_info = f" (Ticket: {ticket_id})" if ticket_id else ""
        logger.info("tool: Escalating to human. Reason: %s%s", reason, ticket_info)

        return (
            f"🔔 Your request has been escalated to a human IT support agent.\n"
            f"  Reason  : {reason}\n"
            f"  Ticket  : {ticket_id or 'N/A'}\n\n"
            f"An agent will contact you shortly. "
            f"Average wait time during business hours is 15–30 minutes.\n"
            f"If urgent, please call the IT helpdesk directly at ext. 5555."
        )

    except Exception as exc:
        logger.error("tool_error: escalate_to_human failed: %s", exc)
        return f"Error processing escalation: {exc}"


# ---------------------------------------------------------------------------
# Convenience list — imported by agent.py to bind tools to the LLM
# ---------------------------------------------------------------------------

ALL_TOOLS = [search_kb, create_ticket, check_device_status, escalate_to_human]
