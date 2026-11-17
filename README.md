# IT Support Copilot 🤖

An async, agent-based IT helpdesk built with **FastAPI + LangGraph + Google Gemini**.  
This is a portfolio project demonstrating how to build a production-style AI support service with tool calling, conversation memory, and adaptive cards — all without real credentials.

---

## Architecture

```mermaid
graph TD
    A[User / Teams Webhook] -->|POST /chat or /webhook/teams| B(FastAPI)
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
docker run -p 8000:8000 -e GOOGLE_API_KEY=your_key_here it-support-copilot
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

## Limitations

> This project is a **simulation** designed for learning and portfolio demonstration.

- **Ticketing is mocked**: Tickets are written to a local `data/tickets.json` file. There is no connection to real ticketing systems (ServiceNow, Jira, etc.).
- **Device diagnostics are mocked**: `check_device_status` returns deterministic fake data based on a hash of the device ID. No real device is queried.
- **Teams integration is simulated**: `/webhook/teams` accepts and returns the Teams Adaptive Card format but does not connect to a real Microsoft Teams bot registration.
- **Knowledge base is static**: The 15 KB articles are hand-written. A real system would sync articles from a CMS or Confluence.
- **No authentication**: The API has no auth. Add OAuth2 or API keys before any production use.
- **In-memory FAISS**: The vector index lives in RAM and is rebuilt on every startup. A real deployment would use a persistent vector database.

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
├── eval/
│   └── run_eval.py      # optional evaluation script
├── .env.example
├── requirements.txt
├── Dockerfile
├── README.md
└── LEARNING_NOTES.md
```
