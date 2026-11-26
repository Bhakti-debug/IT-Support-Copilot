"""
evals/eval_retrieval.py — Retrieval benchmark (FAISS Semantic vs. Keyword Fallback)
=================================================================================
Measures hit@1 and hit@3 on:
  - Group A: 30 generated non-technical questions
  - Group B: 10 user-provided questions
Also evaluates 5 out-of-scope and 5 vague queries separately (retrieval scores + live agent response).
Saves raw JSON results to evals/results/.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.kb as kb
from app.agent import reset_graph, run_agent
from evals.datasets import (
    OUT_OF_SCOPE_QUERIES,
    RESULTS_DIR,
    RETRIEVAL_GROUP_A,
    RETRIEVAL_GROUP_B,
    VAGUE_QUERIES,
    get_run_metadata,
)


def _eval_group(questions: list[dict[str, str]], method: str) -> dict:
    """Evaluate hit@1 and hit@3 using either semantic (FAISS) or keyword search."""
    hit1 = 0
    hit3 = 0
    details = []

    for item in questions:
        if method == "semantic":
            results = kb._semantic_search(item["query"], top_k=3)
        else:
            results = kb._keyword_search(item["query"], top_k=3)

        top_ids = [r["article"].id for r in results]
        top_scores = [round(float(r["score"]), 4) for r in results]
        is_hit1 = len(top_ids) > 0 and top_ids[0] == item["expected_id"]
        is_hit3 = item["expected_id"] in top_ids

        if is_hit1:
            hit1 += 1
        if is_hit3:
            hit3 += 1

        details.append({
            "id": item["id"],
            "query": item["query"],
            "expected_id": item["expected_id"],
            "top_3_ids": top_ids,
            "top_3_scores": top_scores,
            "hit_at_1": is_hit1,
            "hit_at_3": is_hit3,
        })

    n = len(questions)
    return {
        "count": n,
        "hit_at_1": hit1,
        "hit_at_1_pct": round(100 * hit1 / n, 2) if n else 0.0,
        "hit_at_3": hit3,
        "hit_at_3_pct": round(100 * hit3 / n, 2) if n else 0.0,
        "details": details,
    }


async def _eval_special_queries(queries: list[dict[str, str]], prefix: str) -> list[dict]:
    """Run out-of-scope or vague queries through FAISS retrieval AND live agent."""
    out = []
    for item in queries:
        sem_res = kb._semantic_search(item["query"], top_k=3)
        top_matches = [
            {"id": r["article"].id, "title": r["article"].title, "score": round(float(r["score"]), 4)}
            for r in sem_res
        ]
        try:
            agent_res = await run_agent(
                message=item["query"],
                thread_id=f"eval-special-{prefix}-{item['id']}",
            )
            agent_output = {
                "reply": agent_res["reply"],
                "tools_used": agent_res["tools_used"],
                "ticket_id": agent_res["ticket_id"],
                "escalated": agent_res["escalated"],
                "error": None,
            }
        except Exception as exc:
            agent_output = {"reply": None, "tools_used": [], "error": str(exc)}

        out.append({
            "id": item["id"],
            "query": item["query"],
            "faiss_top_3": top_matches,
            "agent_response": agent_output,
        })
    return out


async def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    meta = get_run_metadata()

    print("Building FAISS index with Gemini embeddings...")
    kb.build_index()
    if kb._vector_store is None:
        raise RuntimeError("FAISS index failed to build; cannot run semantic retrieval eval.")

    print("Running Group A (30 generated questions)...")
    group_a_semantic = _eval_group(RETRIEVAL_GROUP_A, "semantic")
    group_a_keyword = _eval_group(RETRIEVAL_GROUP_A, "keyword")

    print("Running Group B (10 user-added questions)...")
    group_b_semantic = _eval_group(RETRIEVAL_GROUP_B, "semantic")
    group_b_keyword = _eval_group(RETRIEVAL_GROUP_B, "keyword")

    reset_graph()
    print("Evaluating 5 Out-of-Scope queries...")
    out_of_scope = await _eval_special_queries(OUT_OF_SCOPE_QUERIES, "oos")

    print("Evaluating 5 Vague queries...")
    vague = await _eval_special_queries(VAGUE_QUERIES, "vague")

    report = {
        "meta": meta,
        "group_a_generated_30": {
            "semantic": group_a_semantic,
            "keyword": group_a_keyword,
        },
        "group_b_user_10": {
            "semantic": group_b_semantic,
            "keyword": group_b_keyword,
        },
        "out_of_scope_5": out_of_scope,
        "vague_5": vague,
    }

    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = RESULTS_DIR / f"retrieval_{ts_slug}.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n=== RETRIEVAL RESULTS SUMMARY ===")
    for label, g in [("Group A (30 generated)", report["group_a_generated_30"]), ("Group B (10 user)", report["group_b_user_10"])]:
        s, k = g["semantic"], g["keyword"]
        print(f"{label}:")
        print(f"  Semantic (FAISS) : hit@1 = {s['hit_at_1']}/{s['count']} ({s['hit_at_1_pct']}%), hit@3 = {s['hit_at_3']}/{s['count']} ({s['hit_at_3_pct']}%)")
        print(f"  Keyword (difflib): hit@1 = {k['hit_at_1']}/{k['count']} ({k['hit_at_1_pct']}%), hit@3 = {k['hit_at_3']}/{k['count']} ({k['hit_at_3_pct']}%)")
    print(f"\nSaved raw JSON to: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
