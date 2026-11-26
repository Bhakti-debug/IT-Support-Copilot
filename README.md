# IT Support Copilot 🤖

An async, agent-based IT helpdesk built with **FastAPI + LangGraph + Google Gemini**.  
This is a learning and portfolio AI support service demonstrating tool calling, conversation memory, and adaptive cards with mocked enterprise integrations.

---

## Architecture

```mermaid
graph TD
    A[User / Teams Webhook] -->|HTTPS POST /chat or /webhook/teams| CR[Google Cloud Run Container]
    SM[(Secret Manager: GOOGLE_API_KEY)] -.->|Runtime Env| CR
    CR --> B(FastAPI)
    B --> C{LangGraph Agent}
    C -->|search_kb| D[(FAISS Knowledge Base)]
    C -->|create_ticket| E[(tickets.json)]
    C -->|check_device_status| F[Mock Diagnostics]
    C -->|escalate_to_human| G[Escalation Message]
    C -->|LLM calls| H[Google Gemini API]
    B --> I[Adaptive Card JSON]
```

### Key Components

| File | Responsibility |
|---|---|
| `app/config.py` | Loads `.env`, exposes settings |
| `app/kb.py` | FAISS semantic search + keyword fallback |
| `app/tools.py` | 4 LangChain `@tool` functions |
| `app/agent.py` | Explicit LangGraph ReAct graph + MemorySaver |
| `app/schemas.py` | Pydantic v2 request/response models |
| `app/cards.py` | Adaptive Card builder for Teams |
| `app/main.py` | FastAPI endpoints |

---

## Local Setup

### Prerequisites
- Python 3.11+
- A Google API key with Gemini access ([get one here](https://aistudio.google.com/))

### Steps

```bash
# 1. Clone / navigate to the project
cd it-support-copilot

# 2. Create a virtual environment
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # Mac / Linux

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
copy .env.example .env
# Edit .env and set GOOGLE_API_KEY=your_key_here

# 5. Run the development server
uvicorn app.main:app --reload
```

The API will be available at **http://localhost:8000**  
Interactive docs: **http://localhost:8000/docs**

---

## Running with Docker

```bash
# Build the image
docker build -t it-support-copilot .

# Run with your API key
docker run -p 8080:8080 -e GOOGLE_API_KEY=your_key_here it-support-copilot
```

---

## Example Requests

### Health Check
```bash
curl http://localhost:8000/health
```

### Chat with the Agent
```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "thread_id": "user-session-001",
    "message": "My VPN is not connecting after I changed my password",
    "device_id": "laptop-001"
  }'
```

**Example response:**
```json
{
  "thread_id": "user-session-001",
  "reply": "I found some relevant articles about VPN issues. Here are the steps to try...",
  "ticket_id": null,
  "escalated": false,
  "tools_used": ["search_kb", "check_device_status"]
}
```

### Follow-up in the same conversation (memory!)
```bash
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "thread_id": "user-session-001",
    "message": "None of those steps worked, please log a ticket"
  }'
```

### Simulated Teams Webhook
```bash
curl -X POST http://localhost:8000/webhook/teams \
  -H "Content-Type: application/json" \
  -d '{
    "type": "message",
    "text": "My Outlook is not syncing",
    "from": {"id": "teams-user-456"},
    "conversation": {"id": "teams-conv-789"}
  }'
```

**Returns an Adaptive Card JSON** (rendered as a rich card in real Teams).

### View All Tickets
```bash
curl http://localhost:8000/tickets
```

---

## Running Tests

```bash
# Run all tests
pytest tests/ -v

# Run a specific test file
pytest tests/test_tools.py -v
pytest tests/test_api.py -v
pytest tests/test_agent_routing.py -v
```

Tests do **not** require a real `GOOGLE_API_KEY` — the LLM is mocked.

---

## LangSmith Tracing (Optional)

To enable LangSmith tracing, set these variables in your `.env` — no code changes needed:

```env
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=your_langsmith_key
LANGCHAIN_PROJECT=it-support-copilot
```

---

## Deployment (Google Cloud Run)

- **Live Demo URL:** [https://it-support-copilot-739446116871.asia-south1.run.app/docs](https://it-support-copilot-739446116871.asia-south1.run.app/docs) (`GET /health` for readiness checks)
- **Container & Port Handling:** Packaged with `Dockerfile` (`python:3.11-slim`, `.dockerignore` excluding `.env` and `.venv/`). Uvicorn runs via `CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}` so it binds dynamically to Cloud Run's `$PORT` and receives `SIGTERM` gracefully.
- **Secrets & Service Account:** `GOOGLE_API_KEY` is stored in **Google Cloud Secret Manager** (`google-api-key`) and mounted at runtime via `--set-secrets`. Cloud Run currently runs under the default Compute Engine service account (`739446116871-compute@developer.gserviceaccount.com`) with `roles/secretmanager.secretAccessor` on the secret and `roles/cloudbuild.builds.builder` on the project; for production, use a dedicated service account with only `roles/secretmanager.secretAccessor`.
- **Cost & Scaling Controls:** Deployed to `asia-south1` with `--min-instances 0` (scales to zero when idle) and `--max-instances 1` (bounds cost and keeps in-memory `MemorySaver` consistent while warm). First request after idle takes ~15s (cold start, scale-to-zero).
- **Cleanup:** Delete the service (`gcloud run services delete it-support-copilot --region asia-south1`) or the entire project (`gcloud projects delete <PROJECT_ID>`).

---

## Evaluation Results

All test queries were generated, and expected articles were labeled manually.
Measured against the live agent and Cloud Run deployment (see [EVALS.md](EVALS.md) to rerun; raw JSONs in `evals/results/`):

| Benchmark | Sample Size | Measured Result |
|---|---|---|
| **Retrieval (Semantic FAISS)** — Set A | `n = 30` | **hit@1: 30/30 (100.0%)**, **hit@3: 30/30 (100.0%)** |
| **Retrieval (Keyword Fallback)** — Set A | `n = 30` | hit@1: 12/30 (40.0%), hit@3: 19/30 (63.33%) |
| **Retrieval (Semantic FAISS)** — Set B | `n = 10` | **hit@1: 9/10 (90.0%)**, **hit@3: 10/10 (100.0%)** |
| **Retrieval (Keyword Fallback)** — Set B | `n = 10` | hit@1: 6/10 (60.0%), hit@3: 7/10 (70.0%) |
| **Tool Routing, Chitchat, Prompt Injection & 2-Turn Memory** | `25 × 3 runs` | **24/25 (96.0%)**, **25/25 (100.0%)**, **24/25 (96.0%)**; **3/3** prompt-injection zero-leak |
| **Out-of-Scope & Vague Queries** | `5 OOS + 5 vague` | **Vague: 5/5** clarified (`[]` tools); **OOS: 4/5** redirected, **1/5** (`OS5`) logged IT ticket before IT-scope prompt fix (**5/5** redirected on live Cloud Run after fix) |
| **Live Cloud Run Warm Latency** (`POST /chat`) | `n = 30` | **min: 2.32s**, **p50: 3.77s**, **p95: 24.81s**, **max: 39.62s** (`30/30` HTTP 200; p95/max due to upstream Gemini 503 retries) |
| **Live Cloud Run Cold Start** (natural idle >8h) | `n = 1` | **15.01s** (`200 OK`) |
| **Live Cloud Run Concurrency** (bursts of 5, 10; stop on error) | `5`, then `10` | **Burst 5: 5/5 (100%)**; **Burst 10: 5/10 (50%)** — stopped at 10 due to upstream Gemini Free Tier **15 RPM `429`** quota limit |

> *Routing note:* In Runs 1 and 3, only `M25` (2-turn memory) failed the script's `reply` text check because the reply omitted repeating `"Outlook"`, while `data/tickets.json` confirmed the saved ticket summaries (`INC8712618`, `INC5095997`) did retain the Outlook context.

---

## Limitations

> This project is a **simulation** designed for learning and portfolio demonstration.

- **Ticketing is mocked**: Tickets are written to a local `data/tickets.json` file. There is no connection to real ticketing systems (ServiceNow, Jira, etc.).
- **Device diagnostics are mocked**: `check_device_status` returns deterministic fake data based on a hash of the device ID. No real device is queried.
- **Teams integration is simulated**: `/webhook/teams` accepts and returns the Teams Adaptive Card format but does not connect to a real Microsoft Teams bot registration.
- **Knowledge base is static**: The 15 KB articles are hand-written. A real system would sync articles from a CMS or Confluence.
- **No authentication & free-tier quota**: The API has no auth. Add OAuth2 or API keys before any production use. Because the public demo URL has no auth and uses a free-tier Gemini key (15 RPM), it can return `429` or `500` errors under load.
- **Stateless container memory**: `MemorySaver` stores threads in RAM, which is wiped on scale-to-zero/restarts and would not share state across multiple workers (`PostgresSaver` or `RedisSaver` is needed for multi-instance production).
- **In-memory FAISS & upstream quotas**: The vector index lives in RAM and is rebuilt on every cold start; under concurrent load, the Gemini Free Tier enforces a 15 RPM limit (`429 RESOURCE_EXHAUSTED`) and occasional `503` demand spikes.

---

## Project Structure

```
it-support-copilot/
├── app/
│   ├── __init__.py
│   ├── config.py        # env vars & settings
│   ├── kb.py            # FAISS knowledge base
│   ├── tools.py         # 4 LangChain tools
│   ├── agent.py         # LangGraph graph
│   ├── schemas.py       # Pydantic models
│   ├── cards.py         # Adaptive Card builder
│   └── main.py          # FastAPI endpoints
├── data/
│   ├── kb.json          # 15 IT FAQ articles
│   └── tickets.json     # created at runtime
├── tests/
│   ├── test_tools.py
│   ├── test_api.py
│   └── test_agent_routing.py
├── evals/
│   ├── datasets.py          # locked evaluation datasets
│   ├── eval_retrieval.py    # FAISS vs keyword retrieval eval
│   ├── eval_routing.py      # 3-run routing, chitchat, injection & memory eval
│   ├── eval_latency.py      # Cloud Run warm & cold-start latency
│   ├── eval_reliability.py  # Cloud Run concurrency bursts (5, 10, 20)
│   └── results/             # timestamped raw JSON outputs
├── .dockerignore
├── .env.example
├── .gitignore
├── requirements.txt
├── Dockerfile
├── pytest.ini
├── EVALS.md
├── README.md
└── LEARNING_NOTES.md
```
