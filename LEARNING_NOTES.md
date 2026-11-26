# Learning Notes — IT Support Copilot

A plain-English guide to the concepts used in this project.  
Read this before your interview! 🎯

---

## 1. What is Tool Calling?

**Tool calling** (also called "function calling") is a way to give an LLM the ability to trigger external actions.

Here's how it works:

1. **You define tools** — Python functions with clear docstrings.
2. **You register them with the LLM** using `llm.bind_tools([tool1, tool2])`.
3. **When you send a message**, the LLM decides: "Should I call a tool, or answer directly?"
4. **If the LLM wants to call a tool**, it returns a special response — not text, but a structured `tool_call` object containing the function name and arguments.
5. **Your code runs the actual function** and sends the result back to the LLM.
6. **The LLM reads the result** and continues reasoning.

**In plain English**: You're teaching the LLM "here are the buttons you can press" (via docstrings), and the LLM decides when to press them. The actual button-pressing (tool execution) always happens in your Python code — the LLM never executes code directly.

**In this project:**
- `search_kb` → presses the "search knowledge base" button
- `create_ticket` → presses the "create ticket" button
- `check_device_status` → presses the "check device" button
- `escalate_to_human` → presses the "get a human" button

---

## 2. How the LangGraph Graph Flows (Node by Node)

A LangGraph graph is a **state machine**. Think of it like a flowchart where:
- **State** = a shared dictionary passed between steps (in our case, the list of messages)
- **Nodes** = functions that do work and update the state
- **Edges** = connections between nodes (which node runs next)

### Our graph, step by step:

```
START → model_node → (decision) → tool_node → model_node → ... → END
```

**Step 1 — START → model_node**  
The user's message is placed into the state as a `HumanMessage`.  
The graph always starts at `model_node`.

**Step 2 — model_node runs**  
The node takes the full conversation history from the state, prepends the system prompt, and calls the Gemini LLM.  
The LLM returns either:
- An `AIMessage` with `tool_calls` → "I want to call a tool"
- A plain `AIMessage` with text → "Here is my final answer"

The returned message is appended to the state automatically (via the `add_messages` reducer).

**Step 3 — Conditional edge: `tools_condition`**  
LangChain's built-in `tools_condition` function checks the last message in the state:
- If it has `tool_calls` → route to `tool_node`
- If it has no `tool_calls` → route to `END`

**Step 4 — tool_node runs** *(only if tool_calls exist)*  
`ToolNode` reads the `tool_calls` from the last `AIMessage`, finds the matching Python function by name, calls it with the given arguments, and wraps the return value in a `ToolMessage`.  
This `ToolMessage` is appended to the state.

**Step 5 — Back to model_node**  
The edge `tools → model` sends us back to the LLM with the new `ToolMessage` in the history.  
The LLM now has the tool result and can decide: call another tool, or give the final answer.

**This loop continues** until the LLM produces a message with no `tool_calls`.

---

## 3. How Memory / thread_id Works

LangGraph's `MemorySaver` is a **checkpointer** — it saves the graph state after each step.

**Without memory**: every call to `ainvoke()` starts with an empty state. The agent forgets everything.

**With MemorySaver**: the state (message history) is saved to an in-memory dictionary after each node runs. The key is `thread_id`.

```python
config = {"configurable": {"thread_id": "user-session-001"}}
await graph.ainvoke({"messages": [HumanMessage("My VPN is broken")]}, config=config)
# → State saved under key "user-session-001"

await graph.ainvoke({"messages": [HumanMessage("Still not working")]}, config=config)
# → Loads previous state, appends new message, continues conversation
```

Each `thread_id` is an isolated conversation. User A and User B have separate memories.

**In production**: replace `MemorySaver` (RAM) with `PostgresSaver` or a Redis-backed checkpointer (`RedisSaver`) so state persists across server restarts and is shared across multiple Cloud Run / Uvicorn worker instances.

---

## 4. How the Async FastAPI Endpoint Calls the Agent

```
POST /chat  →  async def chat(body: ChatRequest)
                   ↓
              await run_agent(message, thread_id, device_id)
                   ↓
              graph = _get_graph() → await graph.ainvoke(state, config)
                   ↓
              Gemini API called (network I/O — awaited)
                   ↓
              Normalize reply content blocks & extract tools_used → ChatResponse JSON
```

**Note on `tools_used` & content blocks (`app/agent.py`):**
- `run_agent()` scans `final_state["messages"]`, which includes prior turns from `MemorySaver`, so `tools_used` is cumulative across the thread rather than per-turn only.
- `langchain-google-genai` can return `AIMessage.content` as a list of `{"type": "text", "text": "..."}` dicts, so `run_agent()` normalizes list blocks into a plain string before returning `ChatResponse`.

**Why async?**  
When we `await` the Gemini API call, Python's event loop is free to handle other incoming HTTP requests. This is "non-blocking I/O" — the server stays responsive even while waiting for the LLM.

**FastAPI + Pydantic**: Pydantic automatically validates the request body. If `message` is empty, Pydantic raises a `ValidationError` and FastAPI returns HTTP 422 — before our code even runs.

---

## 5. How the FAISS Knowledge Base Works

FAISS = Facebook AI Similarity Search — a library for fast vector search.

**The idea**: each KB article is converted into a "vector" (a list of 3072 numbers for `models/gemini-embedding-001`) by the Gemini embedding model. Articles about similar topics end up close together in this vector space.

**At startup** (`build_index()`):
1. Load all 15 articles from `kb.json`
2. For each article, call `GoogleGenerativeAIEmbeddings` to get a vector
3. Store all vectors in a FAISS index (in RAM)

**At query time** (`retrieve(query)`):
1. Embed the user's query into a vector
2. FAISS finds the K nearest article vectors (cosine/L2 distance)
3. Return the matching articles with a relevance score

**Fallback**: if embeddings fail (bad API key), `difflib.SequenceMatcher` does simple text overlap scoring instead.

---

## 6. The Adaptive Card (Teams Simulation)

Microsoft Teams renders messages as "Adaptive Cards" — structured JSON that Teams displays as rich UI elements (titles, bullets, badges, buttons).

Our `/webhook/teams` endpoint:
1. Receives a simplified Teams-style activity JSON
2. Runs the agent
3. Builds a card via `build_adaptive_card()` in `cards.py`
4. Returns the card JSON

This is a **simulation** — we don't have a real Teams bot registration.  
In a real bot, you'd POST the card to `activity.serviceUrl` using the Teams Bot Framework SDK.

---

## 7. 10 Likely Interview Questions (with Short Answers)

---

**Q1: What is LangGraph and why did you use it instead of a simple loop?**

LangGraph is a library for building stateful, multi-step AI applications as explicit graphs (nodes + edges). I used it instead of a manual loop because:
- State management is built in (the `AgentState` TypedDict)
- Memory (MemorySaver/checkpointer) is wired into the graph
- It makes the flow visual and debuggable
- It scales to more complex workflows (parallel branches, human-in-the-loop)

---

**Q2: What is the difference between `invoke` and `ainvoke` in LangGraph?**

`invoke` is synchronous — it blocks the thread until done.  
`ainvoke` is asynchronous — it uses `await` so the event loop can do other work while waiting (e.g., while the Gemini API responds). We use `ainvoke` because FastAPI is async and we don't want to block the server.

---

**Q3: How does the agent decide which tool to call?**

The LLM reads each tool's docstring (sent as part of the system message). Based on the user's message and the conversation context, the LLM decides which tool's description best matches what it needs to do next. The LLM returns a `tool_call` object (function name + args) — not actual execution.

---

**Q4: What is a "reducer" in LangGraph state?**

A reducer defines how to update a state field when multiple nodes write to it.  
`add_messages` is the reducer for `messages` — instead of overwriting the list, it appends new messages. This is how conversation history accumulates automatically.

---

**Q5: What does `MemorySaver` do and what are its limitations?**

`MemorySaver` stores the graph state (message history) in a Python dictionary in RAM, keyed by `thread_id`. It gives the agent conversation memory across turns.  
Limitations: data is lost on server restart and not shared across multiple Cloud Run / Uvicorn worker instances. For production, use `PostgresSaver` or a Redis-backed checkpointer (`RedisSaver`).

---

**Q6: Why do you use `@tool` decorator from LangChain?**

The `@tool` decorator does three things:
1. Wraps the function so it can be passed to `llm.bind_tools()`
2. Extracts the docstring to create the tool description the LLM reads
3. Extracts type hints to build the JSON schema that tells the LLM what arguments to pass

Without `@tool`, you'd have to write this JSON schema manually.

---

**Q7: What happens if search_kb fails (e.g., network error)?**

Every tool has a `try/except` block. On failure, it returns an error string like `"Error searching knowledge base: ..."` instead of raising an exception. This means the agent continues — it sees the error message and can decide to try a different approach or tell the user. If a tool raised an exception, the whole agent would crash.

---

**Q8: How does the FAISS retrieval work and why use it over a database?**

FAISS converts the user's query into a vector using Gemini embeddings, then finds the KB articles whose vectors are closest (most similar). This gives semantic search — "VPN keeps dropping" matches the VPN article even though those exact words aren't in the title.

FAISS is used instead of a database because: it's in-memory (no server), fast, and perfect for small datasets like our 15 articles. For thousands of articles, you'd use a persistent vector database like Pinecone or Weaviate.

---

**Q9: What is Pydantic used for in this project?**

Pydantic v2 is used for:
1. **Request validation**: `ChatRequest` automatically validates that `message` is non-empty, `thread_id` exists, etc. FastAPI returns HTTP 422 if validation fails.
2. **Response serialisation**: `ChatResponse` ensures the JSON response always has the exact expected shape.
3. **Data contracts**: `KBArticle` and `Ticket` models mirror the JSON file shapes.

---

**Q10: If this were a real production system, what would you change?**

1. **Auth**: Add OAuth2 / API keys to protect endpoints.
2. **Real ticketing**: Replace `tickets.json` with a real ServiceNow or Jira API call.
3. **Persistent memory**: Replace `MemorySaver` with `PostgresSaver` (Cloud SQL) or `RedisSaver` (Memorystore).
4. **Persistent vector store**: Replace in-memory FAISS with Pinecone/Weaviate.
5. **Real Teams bot**: Register a bot with Azure Bot Service and implement the proper Activity Handler.
6. **Rate limiting**: Add throttling per user/thread to prevent API abuse.
7. **Observability**: Enable LangSmith tracing + structured logging to Datadog/CloudWatch.
8. **CI/CD**: Add GitHub Actions to run tests on every pull request.
