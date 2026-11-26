# EVALS.md — Reproducible Evaluation Suite

This document explains how to rerun every benchmark in the `/evals` folder and how each metric is measured.

---

## Folder Structure

```text
evals/
├── datasets.py          # Locked test sets (30 + 10 additional generated retrieval queries, 5 OOS, 5 vague, 25 routing/memory)
├── eval_retrieval.py    # FAISS semantic vs. difflib keyword fallback (hit@1, hit@3) + OOS/vague agent behavior
├── eval_routing.py      # 25-case routing, chitchat, prompt-injection & 2-turn memory suite (3 runs)
├── eval_latency.py      # Live Cloud Run warm latency (30 sequential) & natural cold-start trials
├── eval_reliability.py  # Live Cloud Run concurrency bursts (5, 10, 20; stops on first error)
└── results/             # Timestamped raw JSON outputs with UTC timestamp and git commit hash
```

*(Note: Expected article IDs for all retrieval queries were labeled manually against `data/kb.json` before running.)*

---

## Prerequisites

1. Virtual environment activated with dependencies installed (`requirements.txt`).
2. Valid `GOOGLE_API_KEY` in `.env` (for retrieval & routing scripts).
3. Live Cloud Run service deployed (`CLOUD_RUN_URL` set in `evals/datasets.py`).

---

## Commands to Rerun

### 1. Retrieval Accuracy (Semantic FAISS vs. Keyword Fallback)
Evaluates Group A (30 non-technical generated questions), Group B (10 additional generated queries), 5 out-of-scope, and 5 vague queries (all expected IDs labeled manually against `data/kb.json`):
```powershell
.venv\Scripts\python -u evals/eval_retrieval.py
```

### 2. Tool Routing, Chitchat, Prompt Injection & 2-Turn Memory (3 Runs)
Runs all 25 cases 3 times, logging full `tools_used` per case and checking both expected-tool inclusion and exact tool-set match:
```powershell
.venv\Scripts\python -u evals/eval_routing.py
```

### 3. Live Cloud Run Latency (Warm & Cold Start)
Warm benchmark (1 warmup + 30 sequential requests to `POST /chat`, reporting `min`, `p50`, `p95`, `max`):
```powershell
.venv\Scripts\python -u evals/eval_latency.py --mode warm
```

Cold-start benchmark (3 trials waiting 960s / 16 min between requests for natural scale-to-zero without modifying the service):
```powershell
.venv\Scripts\python -u evals/eval_latency.py --mode cold
```

### 4. Live Cloud Run Reliability (Concurrency Bursts: 5, 10, 20)
Fires concurrent async bursts in steps of 5, 10, and 20, stopping immediately if any non-200 error occurs:
```powershell
.venv\Scripts\python -u evals/eval_reliability.py
```

---

## Latest Measured Results (2026-11-26)

Raw JSON files are saved in `evals/results/`:
- `retrieval_20261126T032747Z.json`
- `routing_20261126T034602Z.json`
- `latency_warm_20261126T035134Z.json`
- `reliability_20261126T035356Z.json`
