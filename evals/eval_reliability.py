"""
evals/eval_reliability.py — Concurrency & reliability benchmark against live Cloud Run
======================================================================================
Runs concurrent POST /chat bursts in steps of 5, 10, and 20.
Logs every HTTP status code and error body.
Stops immediately after any burst that produces errors (does not run larger bursts).
Saves raw JSON results to evals/results/.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals.datasets import CLOUD_RUN_URL, RESULTS_DIR, get_run_metadata


async def _fire_one(client: httpx.AsyncClient, burst_size: int, idx: int, ts: int) -> dict:
    """Send a single concurrent request and record status code, latency, and error body."""
    t0 = time.perf_counter()
    tid = f"eval-rel-b{burst_size}-{idx}-{ts}"
    try:
        resp = await client.post(
            "/chat",
            json={"thread_id": tid, "message": "My VPN is not connecting"},
        )
        elapsed = time.perf_counter() - t0
        body = (
            resp.json()
            if resp.headers.get("content-type", "").startswith("application/json")
            else resp.text
        )
        return {
            "request_index": idx,
            "status_code": resp.status_code,
            "latency_sec": round(elapsed, 3),
            "error_body": None if resp.status_code == 200 else body,
        }
    except Exception as exc:
        elapsed = time.perf_counter() - t0
        return {
            "request_index": idx,
            "status_code": None,
            "latency_sec": round(elapsed, 3),
            "error_body": f"{type(exc).__name__}: {exc}",
        }


async def run_burst(burst_size: int) -> dict:
    """Run `burst_size` concurrent POST /chat requests."""
    ts = int(time.time())
    async with httpx.AsyncClient(base_url=CLOUD_RUN_URL, timeout=120.0) as client:
        tasks = [_fire_one(client, burst_size, i, ts) for i in range(1, burst_size + 1)]
        results = await asyncio.gather(*tasks)

    status_counts = Counter(str(r["status_code"]) for r in results)
    ok_count = sum(1 for r in results if r["status_code"] == 200)
    error_count = burst_size - ok_count
    latencies = [r["latency_sec"] for r in results]

    return {
        "concurrency": burst_size,
        "total_requests": burst_size,
        "success_count": ok_count,
        "error_count": error_count,
        "success_rate_pct": round(100 * ok_count / burst_size, 2),
        "status_code_counts": dict(status_counts),
        "min_latency_sec": round(min(latencies), 3),
        "max_latency_sec": round(max(latencies), 3),
        "requests": results,
    }


async def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    meta = get_run_metadata()

    bursts = []
    stopped_early = False

    for size in (5, 10, 20):
        print(f"Running concurrency burst of {size} requests against {CLOUD_RUN_URL}...")
        res = await run_burst(size)
        bursts.append(res)
        print(
            f"  Burst {size}: {res['success_count']}/{size} OK ({res['success_rate_pct']}%), "
            f"status_codes={res['status_code_counts']}"
        )
        if res["error_count"] > 0:
            print(f"  Errors detected in burst {size} — stopping early as instructed.")
            stopped_early = True
            break

    report = {
        "meta": meta,
        "target_url": CLOUD_RUN_URL,
        "stopped_early_due_to_errors": stopped_early,
        "bursts": bursts,
    }

    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = RESULTS_DIR / f"reliability_{ts_slug}.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved raw JSON to: {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
