"""
kb.py — Knowledge Base loader and semantic retriever
======================================================
Responsibilities:
  1. Load kb.json from disk at import time.
  2. Build a FAISS in-memory vector index using Gemini embeddings.
  3. Expose retrieve(query, top_k) for semantic search.
  4. Fall back to keyword matching if embeddings fail (e.g., bad API key).

WHY FAISS?
  FAISS (Facebook AI Similarity Search) keeps everything in RAM — no database
  server needed.  It is perfect for a small corpus like our 15 articles.

WHY a fallback?
  If the GOOGLE_API_KEY is missing or invalid during development/tests, the
  whole app would crash on startup.  The fallback lets tests run without a key.
"""

from __future__ import annotations

import difflib
import json
import logging
from typing import Any

from app.config import EMBEDDING_MODEL, GOOGLE_API_KEY, KB_PATH
from app.schemas import KBArticle

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 1. Load articles from disk
# ---------------------------------------------------------------------------

def _load_articles() -> list[KBArticle]:
    """Read kb.json and parse it into a list of KBArticle objects."""
    with open(KB_PATH, encoding="utf-8") as f:
        raw: list[dict[str, Any]] = json.load(f)
    return [KBArticle(**item) for item in raw]


# Load once at module import time so every request reuses the same list.
ARTICLES: list[KBArticle] = _load_articles()


# ---------------------------------------------------------------------------
# 2. Build the vector index (FAISS + Gemini embeddings)
# ---------------------------------------------------------------------------

# This variable will hold the FAISS vector store after startup.
# It stays None if embeddings fail (we fall back to keyword search).
_vector_store: Any = None   # type: ignore[type-arg]


def build_index() -> None:
    """
    Called once at app startup (from main.py lifespan).
    Embeds every article's title + content and stores them in a FAISS index.
    Sets the module-level _vector_store variable on success.
    """
    global _vector_store

    if not GOOGLE_API_KEY:
        logger.warning(
            "retrieval_error: GOOGLE_API_KEY not set — "
            "knowledge base will use keyword fallback."
        )
        return

    try:
        # Lazy import so the app can still start if langchain-community is
        # somehow missing (unlikely but defensive).
        from langchain_community.vectorstores import FAISS
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        # Build the text corpus: combine title and content for richer embeddings.
        texts = [f"{a.title}\n\n{a.content}" for a in ARTICLES]

        # Metadata stored alongside each vector — we use it to map a search
        # result back to the original article.
        metadatas = [{"id": a.id, "title": a.title} for a in ARTICLES]

        embeddings = GoogleGenerativeAIEmbeddings(
            model=EMBEDDING_MODEL,
            google_api_key=GOOGLE_API_KEY,
        )

        # FAISS.from_texts calls the embedding model for each text and stores
        # the resulting vectors in RAM.
        _vector_store = FAISS.from_texts(
            texts=texts,
            embedding=embeddings,
            metadatas=metadatas,
        )
        logger.info(
            "Knowledge base index built: %d articles indexed using embedding model '%s'.",
            len(ARTICLES),
            EMBEDDING_MODEL,
        )

    except Exception as exc:
        # Don't crash the app — log the error and fall back to keyword search.
        logger.warning(
            "retrieval_error: Failed to build FAISS index (%s). "
            "Falling back to keyword search.",
            exc,
        )
        _vector_store = None


# ---------------------------------------------------------------------------
# 3. Retrieval function
# ---------------------------------------------------------------------------

def retrieve(query: str, top_k: int = 3) -> list[dict[str, Any]]:
    """
    Search the knowledge base for articles relevant to `query`.

    Returns a list of dicts, each with:
      - "article": KBArticle
      - "score": float (higher = more relevant)
      - "method": "semantic" or "keyword"

    Uses FAISS semantic search when available, keyword matching as fallback.
    """
    if _vector_store is not None:
        return _semantic_search(query, top_k)
    else:
        return _keyword_search(query, top_k)


def _semantic_search(query: str, top_k: int) -> list[dict[str, Any]]:
    """
    Use FAISS similarity search.
    similarity_search_with_score returns (Document, distance) pairs.
    Lower distance = more similar, so we convert to a 0-1 score.
    """
    try:
        # Returns list of (LangChain Document, float distance)
        results = _vector_store.similarity_search_with_score(query, k=top_k)

        output = []
        for doc, distance in results:
            # Find the matching KBArticle by ID stored in metadata.
            article_id = doc.metadata["id"]
            article = next((a for a in ARTICLES if a.id == article_id), None)
            if article:
                # Convert L2 distance to a rough similarity score (0 to 1).
                # This is approximate — FAISS uses L2 by default.
                score = float(1 / (1 + distance))
                output.append({"article": article, "score": score, "method": "semantic"})

        return output

    except Exception as exc:
        logger.warning("retrieval_error: Semantic search failed (%s). Falling back.", exc)
        return _keyword_search(query, top_k)


def _keyword_search(query: str, top_k: int) -> list[dict[str, Any]]:
    """
    Simple keyword fallback using difflib sequence matching.
    Scores each article by how much the query overlaps with its text.
    Not as smart as semantic search, but works with no API key.
    """
    query_lower = query.lower()
    scored = []

    for article in ARTICLES:
        # Combine title, content, and tags for matching.
        corpus = f"{article.title} {article.content} {' '.join(article.tags)}".lower()

        # difflib ratio gives a 0.0-1.0 similarity score.
        ratio = difflib.SequenceMatcher(None, query_lower, corpus).ratio()

        # Also boost score if any tag is an exact substring of the query.
        tag_boost = sum(1 for tag in article.tags if tag in query_lower) * 0.1

        scored.append({"article": article, "score": ratio + tag_boost, "method": "keyword"})

    # Sort descending by score, return top_k.
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]
