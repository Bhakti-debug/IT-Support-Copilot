"""
schemas.py — Pydantic v2 data models
======================================
Defines every request/response shape used by the API.
Keeping schemas in one file makes it easy to see the data contracts at a glance.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Knowledge Base
# ---------------------------------------------------------------------------

class KBArticle(BaseModel):
    """Mirrors one entry in data/kb.json."""

    id: str
    title: str
    content: str
    tags: list[str]


# ---------------------------------------------------------------------------
# Tickets
# ---------------------------------------------------------------------------

# Valid priority levels — the LLM must pick one of these.
Priority = Literal["low", "medium", "high", "critical"]

class Ticket(BaseModel):
    """Represents a mock IT support ticket stored in data/tickets.json."""

    ticket_id: str                    # e.g. "INC0001234"
    summary: str
    priority: Priority
    category: str
    status: str = "Open"
    created_at: datetime = Field(default_factory=datetime.utcnow)
    thread_id: str | None = None      # which conversation created this ticket


# ---------------------------------------------------------------------------
# Chat API
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    """Body of POST /chat."""

    thread_id: str = Field(
        ...,
        description="Unique conversation ID. Reuse the same ID across turns to maintain memory.",
        min_length=1,
    )
    message: str = Field(
        ...,
        description="The user's message.",
        min_length=1,
    )
    device_id: str | None = Field(
        default=None,
        description="Optional device identifier for diagnostics (e.g. 'laptop-001').",
    )

    @field_validator("message")
    @classmethod
    def message_not_blank(cls, v: str) -> str:
        """Reject messages that are only whitespace."""
        if not v.strip():
            raise ValueError("message must not be blank")
        return v.strip()


class ChatResponse(BaseModel):
    """Body of the response from POST /chat."""

    thread_id: str
    reply: str                        # The agent's final answer to the user
    ticket_id: str | None = None      # Set if create_ticket was called
    escalated: bool = False           # True if escalate_to_human was called
    tools_used: list[str] = Field(default_factory=list)  # Names of tools invoked


# ---------------------------------------------------------------------------
# Teams Webhook
# ---------------------------------------------------------------------------

class TeamsFrom(BaseModel):
    """Simplified 'from' field inside a Teams activity."""
    id: str                           # Teams user ID


class TeamsConversation(BaseModel):
    """Simplified 'conversation' field inside a Teams activity."""
    id: str                           # Used as thread_id


class TeamsActivity(BaseModel):
    """
    Simplified Microsoft Teams bot activity payload.
    A real Teams bot receives a much richer Activity object —
    we only model the fields we actually use.

    NOTE: 'from' is a Python keyword.  We use a model_validator (mode='before')
    to rename the incoming JSON key 'from' → 'from_' before Pydantic validates.
    This avoids both the naming conflict and Pydantic alias warnings.
    """

    type: str                         # e.g. "message"
    text: str                         # The user's message text
    from_: TeamsFrom                  # renamed from the JSON key 'from'
    conversation: TeamsConversation

    @model_validator(mode="before")
    @classmethod
    def _remap_from_key(cls, data: dict) -> dict:
        """
        Runs before field validation.  Renames the JSON key 'from' to 'from_'
        so Python doesn't see the reserved keyword.
        """
        if isinstance(data, dict) and "from" in data:
            data["from_"] = data.pop("from")
        return data

