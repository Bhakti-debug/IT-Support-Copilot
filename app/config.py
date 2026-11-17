"""
config.py — Application configuration
======================================
Loads environment variables from the .env file (via python-dotenv) and exposes
them as typed Python constants.  Every other module imports from here so that
env-var names are only written once.

MODEL NAMES (single source of truth):
  CHAT_MODEL    — the Gemini model used by the LangGraph agent for reasoning.
  EMBEDDING_MODEL — the Gemini model used by FAISS to embed KB articles.

  Both can be overridden via .env without touching any code.
  Determined by running: python diag_models.py against the real API key.

  Chat:   models/gemini-3.8-flash
    → Listed as available for generateContent, stable non-preview flash model.
    → gemini-2.5-flash returned 404 "no longer available to new users."

  Embed:  models/gemini-embedding-001
    → Only stable (non-preview) embedContent model available to this key.
    → models/text-embedding-004 returned 404 (not in this key's allowlist).
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Load .env file
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# override=False means real env vars (e.g., Docker -e flags) take priority.
load_dotenv(PROJECT_ROOT / ".env", override=False)

# ---------------------------------------------------------------------------
# Google / Gemini settings
# ---------------------------------------------------------------------------
GOOGLE_API_KEY: str = os.environ.get("GOOGLE_API_KEY", "")

# --- Chat model (single source of truth for the agent) ---
# LangGraph agent uses this via ChatGoogleGenerativeAI in agent.py
# models/gemini-3.1-flash-lite is used because models/gemini-2.5-flash is 404 (deprecated)
# and models/gemini-3.8-flash is currently unavailable due to continuous 503/504 high-demand spikes.
CHAT_MODEL: str = os.environ.get("CHAT_MODEL", "models/gemini-3.1-flash-lite")

# --- Embedding model (single source of truth for the KB) ---
# kb.py uses this via GoogleGenerativeAIEmbeddings
# models/gemini-embedding-001 is the active supported embedding model.
EMBEDDING_MODEL: str = os.environ.get(
    "EMBEDDING_MODEL", "models/gemini-embedding-001"
)

# ---------------------------------------------------------------------------
# File paths
# ---------------------------------------------------------------------------
DATA_DIR: Path = PROJECT_ROOT / "data"
KB_PATH: Path = DATA_DIR / "kb.json"
TICKETS_PATH: Path = DATA_DIR / "tickets.json"
