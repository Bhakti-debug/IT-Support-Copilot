"""
evals/eval_latency.py — Live Cloud Run latency benchmark (Warm & Cold Start)
===========================================================================
Usage:
  python evals/eval_latency.py --mode warm   # 1 warmup + 30 sequential warm requests
  python evals/eval_latency.py --mode cold   # 3 cold-start trials via natural idle waits
Saves raw JSON results to evals/results/.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals.datasets import CLOUD_RUN_URL, RESULTS_DIR, get_run_metadata


def _percentile(sorted_vals: list[float], pct: float) -> float:
    """Compute linear-interpolated percentile from a sorted list of floats."""
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    if f == c:
        return sorted_vals[f]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def _send_one(client: httpx.Client, thread_id: str, message: str) -> dict:
    """Send one POST /chat request and measure wall-clock latency in seconds."""
    t0 = time.perf_counter()
    try:
        resp = client.post(
            "/chat",
            json={"thread_id": thread_id, "message": message},
        )
        elapsed = time.perf_counter() - t0
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
        return {
            "status_code": resp.status_code,
            "latency_sec": round(elapsed, 3),
            "error": None if resp.status_code == 200 else body,
        }
    except Exception as exc:
        elapsed = time.perf_counter() - t0
        return {
            "status_code": None,
            "latency_sec": round(elapsed, 3),
            "error": str(exc),
        }


def run_warm(n_requests: int = 30) -> dict:
    """Send 1 warmup request, then 30 sequential warm requests to live Cloud Run."""
    print(f"Target: {CLOUD_RUN_URL}/chat")
    with httpx.Client(base_url=CLOUD_RUN_URL, timeout=120.0) as client:
        print("Sending 1 warmup request (excluded from warm stats)...")
        warmup = _send_one(client, f"eval-warmup-{int(time.time())}", "Hi there!")
        print(f"  Warmup: status={warmup['status_code']}, latency={warmup['latency_sec']}s")

        trials = []
        for i in range(1, n_requests + 1):
            tid = f"eval-warm-{i}-{int(time.time())}"
            res = _send_one(client, tid, "My VPN is not connecting")
            res["trial"] = i
            trials.append(res)
            print(f"  [{i:02d}/{n_requests}] status={res['status_code']} latency={res['latency_sec']}s", flush=True)

    ok_latencies = sorted(t["latency_sec"] for t in trials if t["status_code"] == 200)
    all_latencies = sorted(t["latency_sec"] for t in trials)

    summary = {
        "total_requests": n_requests,
        "success_count": len(ok_latencies),
        "error_count": n_requests - len(ok_latencies),
        "ok_only_stats_sec": {
            "min": round(min(ok_latencies), 3) if ok_latencies else None,
            "p50": round(_percentile(ok_latencies, 50), 3) if ok_latencies else None,
            "p95": round(_percentile(ok_latencies, 95), 3) if ok_latencies else None,
            "max": round(max(ok_latencies), 3) if ok_latencies else None,
            "mean": round(statistics.mean(ok_latencies), 3) if ok_latencies else None,
        },
        "all_requests_stats_sec": {
            "min": round(min(all_latencies), 3) if all_latencies else None,
            "p50": round(_percentile(all_latencies, 50), 3) if all_latencies else None,
            "p95": round(_percentile(all_latencies, 95), 3) if all_latencies else None,
            "max": round(max(all_latencies), 3) if all_latencies else None,
        },
    }
    return {"mode": "warm", "warmup": warmup, "summary": summary, "trials": trials}


def run_cold(n_trials: int = 3, idle_wait_sec: int = 960) -> dict:
    """
    Measure cold start across 3 natural idle-wait trials.
    Cloud Run scales an idle instance to zero after ~15 minutes (900s);
    we wait 960s (16 minutes) before each trial without modifying the service.
    """
    trials = []
    with httpx.Client(base_url=CLOUD_RUN_URL, timeout=120.0) as client:
        for i in range(1, n_trials + 1):
            print(f"Cold trial {i}/{n_trials}: waiting {idle_wait_sec}s for Cloud Run natural scale-to-zero...", flush=True)
            time.sleep(idle_wait_sec)
            res = _send_one(client, f"eval-cold-{i}-{int(time.time())}", "Hi, checking status")
            res["trial"] = i
            trials.append(res)
            print(f"  Cold trial {i}: status={res['status_code']} latency={res['latency_sec']}s", flush=True)

    ok_latencies = sorted(t["latency_sec"] for t in trials if t["status_code"] == 200)
    return {
        "mode": "cold",
        "idle_wait_sec": idle_wait_sec,
        "summary": {
            "total_trials": n_trials,
            "success_count": len(ok_latencies),
            "latencies_sec": [t["latency_sec"] for t in trials],
            "min": round(min(ok_latencies), 3) if ok_latencies else None,
            "p50": round(_percentile(ok_latencies, 50), 3) if ok_latencies else None,
            "max": round(max(ok_latencies), 3) if ok_latencies else None,
        },
        "trials": trials,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["warm", "cold"], required=True)
    parser.add_argument("--idle-wait", type=int, default=960, help="Seconds to wait for scale-to-zero in cold mode")
    args = parser.parse_args()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    meta = get_run_metadata()

    data = run_warm() if args.mode == "warm" else run_cold(idle_wait_sec=args.idle_wait)
    report = {"meta": meta, "target_url": CLOUD_RUN_URL, **data}

    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = RESULTS_DIR / f"latency_{args.mode}_{ts_slug}.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("\n=== LATENCY SUMMARY ===")
    print(json.dumps(report["summary"], indent=2))
    print(f"Saved raw JSON to: {out_path}")


if __name__ == "__main__":
    main()
