"""
main.py — FastAPI application
===============================
This is the entry point for the web server.

ASYNC IN FASTAPI:
  FastAPI is built on top of Starlette which uses asyncio.
  When we define an endpoint as 'async def', FastAPI runs it on the event loop
  without blocking other requests.  This matters because our agent calls the
  Gemini API — a network operation that takes time.  With async, other requests
  can be handled while we wait for Gemini to respond.

LIFESPAN:
  The @asynccontextmanager lifespan function runs startup code (building the KB
  index) before the server starts accepting requests, and cleanup code when the
  server shuts down.  This replaces the older @app.on_event("startup") pattern.
"""

from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from google.genai.errors import ServerError
from langchain_google_genai.chat_models import (
    GoogleAPIError,
    GoogleRateLimitError,
    ModelRateLimitError,
)

from app import kb as kb_module
from app.agent import run_agent
from app.cards import build_adaptive_card
from app.config import TICKETS_PATH
from app.schemas import ChatRequest, ChatResponse, TeamsActivity

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------
# Configure once at the top level.  Other modules use logging.getLogger(__name__)
# which inherits this configuration.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Lifespan — startup and shutdown
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Code before 'yield' runs at startup; code after 'yield' at shutdown.
    We build the FAISS knowledge-base index here so it's ready before any
    request arrives.
    """
    logger.info("Starting IT Support Copilot — building knowledge base index...")
    kb_module.build_index()
    logger.info("Server ready.")
    yield
    # Shutdown — nothing to clean up for an in-memory index.
    logger.info("Server shutting down.")


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(
    title="IT Support Copilot",
    description=(
        "An async, agent-based IT helpdesk service powered by LangGraph and Gemini. "
        "Supports KB search, ticket creation, device diagnostics, and human escalation."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Global error handler — never expose raw stack traces
# ---------------------------------------------------------------------------

@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Catch-all handler.  Logs the full error server-side but returns a clean
    message to the client.
    """
    logger.exception("model_error: Unhandled exception on %s — %s", request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal error occurred. Please try again later."},
    )


def _raise_agent_http_error(exc: Exception, context: str) -> None:
    """
    Log the full exception traceback and map known upstream Gemini rate-limit (429)
    or temporary unavailability (503) errors to clean HTTP status codes.
    """
    logger.exception("model_error: %s — %s", context, exc)
    msg = str(exc)

    if isinstance(exc, (GoogleRateLimitError, ModelRateLimitError)):
        raise HTTPException(
            status_code=429,
            detail="Upstream Gemini API rate limit exceeded. Please retry shortly.",
        ) from exc

    if isinstance(exc, ServerError) and (
        getattr(exc, "code", None) == 503 or "503" in msg or "UNAVAILABLE" in msg
    ):
        raise HTTPException(
            status_code=503,
            detail="Upstream Gemini model is temporarily unavailable. Please retry shortly.",
        ) from exc

    if isinstance(exc, GoogleAPIError):
        if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
            raise HTTPException(
                status_code=429,
                detail="Upstream Gemini API rate limit exceeded. Please retry shortly.",
            ) from exc
        if "503" in msg or "UNAVAILABLE" in msg:
            raise HTTPException(
                status_code=503,
                detail="Upstream Gemini model is temporarily unavailable. Please retry shortly.",
            ) from exc

    # String fallback for wrapped or generic exceptions
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
        raise HTTPException(
            status_code=429,
            detail="Upstream Gemini API rate limit exceeded. Please retry shortly.",
        ) from exc
    if "503" in msg or "UNAVAILABLE" in msg:
        raise HTTPException(
            status_code=503,
            detail="Upstream Gemini model is temporarily unavailable. Please retry shortly.",
        ) from exc

    raise HTTPException(
        status_code=500,
        detail="The AI agent encountered an error. Please try again.",
    ) from exc


# ---------------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------------

@app.get("/health", summary="Health check")
async def health() -> dict:
    """Returns server status and model name.  Useful for readiness probes."""
    from app.config import CHAT_MODEL
    return {"status": "ok", "model": CHAT_MODEL}


# ---------------------------------------------------------------------------
# GET /tickets
# ---------------------------------------------------------------------------

@app.get("/tickets", summary="List all mock tickets")
async def list_tickets() -> list[dict]:
    """
    Returns all tickets stored in data/tickets.json.
    Useful for demonstrating that create_ticket actually persists data.
    """
    if not TICKETS_PATH.exists():
        return []
    try:
        with open(TICKETS_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception as exc:
        logger.exception("tool_error: Failed to read tickets.json — %s", exc)
        raise HTTPException(status_code=500, detail="Could not load tickets.")


# ---------------------------------------------------------------------------
# POST /chat
# ---------------------------------------------------------------------------

@app.post("/chat", response_model=ChatResponse, summary="Chat with the IT agent")
async def chat(body: ChatRequest) -> ChatResponse:
    """
    Main chat endpoint.  Sends the user's message to the LangGraph agent and
    returns a structured response.

    - 'thread_id' maintains conversation memory across multiple calls.
    - 'device_id' is optional — provide it if the issue is device-specific.
    """
    logger.info(
        "POST /chat | thread_id=%s | message='%s'",
        body.thread_id,
        body.message[:80],  # log only first 80 chars
    )

    try:
        result = await run_agent(
            message=body.message,
            thread_id=body.thread_id,
            device_id=body.device_id,
        )
    except Exception as exc:
        _raise_agent_http_error(exc, f"Agent failed for thread {body.thread_id}")

    return ChatResponse(
        thread_id=body.thread_id,
        reply=result["reply"],
        ticket_id=result["ticket_id"],
        escalated=result["escalated"],
        tools_used=result["tools_used"],
    )


# ---------------------------------------------------------------------------
# POST /webhook/teams
# ---------------------------------------------------------------------------

@app.post("/webhook/teams", summary="Simulated Microsoft Teams webhook")
async def teams_webhook(activity: TeamsActivity) -> dict:
    """
    Simulates receiving a message from Microsoft Teams.

    A real Teams bot would receive a full Activity object and POST the reply
    back to Teams' service URL.  Here we simply:
      1. Map conversation.id → thread_id
      2. Run the agent
      3. Return the reply wrapped in an Adaptive Card JSON

    This is a simulation — no real Teams connection is made.
    """
    # Ignore non-message activities (e.g., 'conversationUpdate')
    if activity.type != "message":
        return {"status": "ignored", "reason": f"activity type '{activity.type}' not handled"}

    thread_id = activity.conversation.id
    message = activity.text

    logger.info(
        "POST /webhook/teams | thread_id=%s | user=%s | message='%s'",
        thread_id,
        activity.from_.id,
        message[:80],
    )

    try:
        result = await run_agent(message=message, thread_id=thread_id)
    except Exception as exc:
        _raise_agent_http_error(exc, f"Teams webhook agent failed for thread {thread_id}")

    # Build an Adaptive Card to simulate Teams' rich message rendering.
    card = build_adaptive_card(
        reply=result["reply"],
        ticket_id=result["ticket_id"],
        escalated=result["escalated"],
    )

    return card
