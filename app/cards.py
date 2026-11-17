"""
cards.py — Adaptive Card builder
==================================
Builds a minimal but valid Microsoft Adaptive Card JSON payload.

WHY Adaptive Cards?
  Microsoft Teams renders Adaptive Cards as rich, structured messages instead
  of plain text.  A card can have headers, body text, badges, and buttons.
  Here we build only what's needed for a demo — the shape is valid per the
  Adaptive Cards v1.5 schema (https://adaptivecards.io/explorer/).

This module is intentionally a pure function with no side effects so it's
easy to test and reason about.
"""

from __future__ import annotations


def build_adaptive_card(
    reply: str,
    ticket_id: str | None = None,
    escalated: bool = False,
) -> dict:
    """
    Build an Adaptive Card dict to return as the Teams webhook response.

    Args:
        reply: The agent's text reply to show in the card body.
        ticket_id: If a ticket was created, show it as a badge.
        escalated: If True, add a visual indicator that a human is on the way.

    Returns:
        A dict matching the Adaptive Card schema.  It is JSON-serialisable.
    """
    # --- Card body elements ---
    body: list[dict] = []

    # Header block
    body.append({
        "type": "TextBlock",
        "text": "🤖 IT Support Copilot",
        "weight": "Bolder",
        "size": "Medium",
        "color": "Accent",
    })

    # Separator line
    body.append({"type": "TextBlock", "text": "---", "separator": True})

    # Main reply text — wrap=true so long text doesn't overflow
    body.append({
        "type": "TextBlock",
        "text": reply,
        "wrap": True,
    })

    # Ticket badge (shown only when a ticket was created)
    if ticket_id:
        body.append({
            "type": "TextBlock",
            "text": f"📋 Ticket logged: **{ticket_id}**",
            "wrap": True,
            "color": "Good",
        })

    # Escalation notice
    if escalated:
        body.append({
            "type": "TextBlock",
            "text": "🔔 A human agent has been notified and will contact you shortly.",
            "wrap": True,
            "color": "Warning",
        })

    # --- Assemble the full Adaptive Card payload ---
    card = {
        "type": "AdaptiveCard",
        "version": "1.5",
        "body": body,
        # 'actions' could include buttons (e.g., "View Ticket") — omitted for simplicity
    }

    # Teams requires the card wrapped in an 'attachments' array
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": card,
            }
        ],
    }
