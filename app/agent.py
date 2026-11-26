"""
agent.py — The LangGraph agent graph
======================================
This is the heart of the project.  We build a ReAct-style agent explicitly
(no prebuilt shortcuts) so you can see every node and edge.

HOW A LANGGRAPH GRAPH WORKS (the big picture):
  - A "graph" is a state machine.  State is a dict-like object shared between nodes.
  - Each "node" is a Python function that receives the current state and returns
    updates to the state.
  - "Edges" connect nodes.  A "conditional edge" looks at the state and decides
    which node to go to next.
  - The graph keeps looping until it reaches the special END node.

OUR GRAPH LOOKS LIKE THIS:

         ┌────────────┐
  START ──► model_node │  ◄──────────────────────┐
         └─────┬──────┘                           │
               │                                  │
               │  conditional_edge()              │
               │  "Did the LLM call a tool?"      │
               │                                  │
         ┌─────▼──────┐              ┌────────────┴──────┐
         │    END     │              │  tool_node        │
         └────────────┘              │  (runs the tool)  │
                                     └───────────────────┘
  If YES → go to tool_node → then back to model_node (loop)
  If NO  → go to END (the LLM gave a final answer)

MEMORY:
  LangGraph's MemorySaver stores the message history keyed by thread_id.
  Each call to ainvoke with the same thread_id resumes the same conversation.

LAZY GRAPH INITIALISATION:
  The graph is NOT built at import time.  It is built on the first call to
  run_agent() (see _get_graph()).  This means importing this module in tests
  does not trigger any Google API authentication, so tests can mock the LLM
  before the graph is ever constructed.

  ChatGoogleGenerativeAI IS imported at module level so that
  patch("app.agent.ChatGoogleGenerativeAI") works in tests.
  Importing the class does NOT trigger authentication — only instantiating it does.
"""

from __future__ import annotations

import logging
import re
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI  # imported here for patchability
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

from app.tools import ALL_TOOLS

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# System prompt — describes the agent's personality and decision rules
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are an IT Support Copilot — a friendly, professional AI assistant
for a corporate helpdesk.

Your rules:
1. ALWAYS call search_kb first when a user describes a technical problem.
   Never invent solutions that are not found in the knowledge base.
2. If the knowledge base articles do not resolve the issue, call create_ticket
   to log it for human follow-up.
3. If the user provides a device ID, call check_device_status to retrieve
   diagnostics before giving advice.
4. ALWAYS call escalate_to_human when:
   - The issue is a security incident (phishing, malware, account compromise).
   - The user is clearly frustrated or has asked for a human agent.
   - The problem has persisted after KB search and ticket creation.
5. Be concise, polite, and jargon-free.  Explain technical steps clearly.
6. Never ask for passwords or sensitive credentials.
7. Stay strictly within IT support (devices, software, networks, accounts, and security).
   For non-IT requests (such as HR, payroll, cafeteria, room bookings, or office furniture),
   do NOT call create_ticket — politely redirect the user to HR or Facilities.
"""


# ---------------------------------------------------------------------------
# State definition
# ---------------------------------------------------------------------------

class AgentState(TypedDict):
    """
    The shared state passed between nodes in the graph.

    'messages' uses add_messages as the reducer — this means each node's
    returned messages are APPENDED to the list (not replacing it).
    This is how conversation history accumulates automatically.
    """
    messages: Annotated[list[BaseMessage], add_messages]


# ---------------------------------------------------------------------------
# Lazy graph singleton
# ---------------------------------------------------------------------------

# This holds the compiled graph after the first call to _get_graph().
# None means it hasn't been built yet.
_graph: Any = None


def _build_graph() -> Any:
    """
    Constructs and compiles the LangGraph state machine.

    This is called lazily on the first run_agent() call, NOT at import time.
    That way, tests can patch ChatGoogleGenerativeAI before the graph is built,
    and no Google API auth is triggered just by importing this module.
    """
    # Import config here (not at module top) to avoid loading .env at import time
    # in test environments where GOOGLE_API_KEY is not set.
    from app.config import GOOGLE_API_KEY, CHAT_MODEL

    # --- LLM setup ---
    # We bind tools to the LLM so it knows what tools exist and can emit
    # tool_calls in its response (instead of plain text).
    llm = ChatGoogleGenerativeAI(
        model=CHAT_MODEL,          # defined once in app/config.py
        google_api_key=GOOGLE_API_KEY,
        temperature=0,             # deterministic — better for a support bot
    )
    llm_with_tools = llm.bind_tools(ALL_TOOLS)

    # --- Node 1: model_node ---
    # This node sends the full conversation history to the LLM and gets a response.
    # The first time it runs, we prepend the system prompt.
    def model_node(state: AgentState) -> dict:
        """
        Calls the LLM with the current message history.
        Returns the LLM's response (which may contain tool_calls).

        WHY prepend system prompt here?
          MemorySaver stores raw messages.  By injecting the system prompt
          at call time (not storing it in the graph), we keep the stored
          history clean and always use the latest system prompt.
        """
        messages = [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
        response = llm_with_tools.invoke(messages)
        # Returning a dict with 'messages' triggers the add_messages reducer,
        # which appends 'response' to the state's message list.
        return {"messages": [response]}

    # --- Node 2: tool_node ---
    # LangChain's prebuilt ToolNode reads the tool_calls from the last AIMessage,
    # invokes the corresponding tool functions, and returns ToolMessages with results.
    tool_node = ToolNode(ALL_TOOLS)

    # --- Build the graph ---
    graph_builder = StateGraph(AgentState)

    # Register nodes (name → function)
    graph_builder.add_node("model", model_node)
    graph_builder.add_node("tools", tool_node)

    # Entry point: always start at model_node
    graph_builder.add_edge(START, "model")

    # Conditional edge from model_node:
    #   tools_condition checks if the last message has tool_calls.
    #   If YES → go to "tools" node
    #   If NO  → go to END (agent is done)
    graph_builder.add_conditional_edges(
        "model",          # from this node
        tools_condition,  # this function decides the next node
    )

    # After running tools, always go back to the model node (the loop)
    graph_builder.add_edge("tools", "model")

    # Compile with MemorySaver — this enables per-thread_id conversation history.
    checkpointer = MemorySaver()
    return graph_builder.compile(checkpointer=checkpointer)


def _get_graph() -> Any:
    """
    Returns the compiled graph, building it on first call (lazy singleton).
    Thread-safe enough for single-process FastAPI with asyncio.
    """
    global _graph
    if _graph is None:
        _graph = _build_graph()
    return _graph


def reset_graph() -> None:
    """
    Force the graph to be rebuilt on the next call to _get_graph().
    Used by tests to inject a fresh graph after patching the LLM.
    """
    global _graph
    _graph = None


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

async def run_agent(
    message: str,
    thread_id: str,
    device_id: str | None = None,
) -> dict[str, Any]:
    """
    Run the agent for one user turn.

    Args:
        message: The user's message.
        thread_id: Unique conversation ID.  Reusing the same ID gives the agent
                   memory of previous turns (via MemorySaver).
        device_id: If provided, it is appended to the message so the agent
                   knows a device context exists.

    Returns:
        A dict with keys: reply, tools_used, ticket_id, escalated.
    """
    # Optionally append device_id to the user message so the LLM sees it.
    full_message = message
    if device_id:
        full_message += f"\n[Device ID: {device_id}]"

    # LangGraph config — thread_id is how MemorySaver looks up history.
    config = {"configurable": {"thread_id": thread_id}}

    # Build/reuse the graph (lazy).
    graph = _get_graph()

    # ainvoke runs the graph asynchronously end-to-end.
    # Input: initial state with one human message.
    final_state = await graph.ainvoke(
        {"messages": [HumanMessage(content=full_message)]},
        config=config,
    )

    # --- Extract information from the final state ---
    all_messages: list[BaseMessage] = final_state["messages"]
    last_message = all_messages[-1]
    raw_reply = last_message.content if isinstance(last_message, AIMessage) else str(last_message)
    if isinstance(raw_reply, list):
        reply = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in raw_reply
        )
    else:
        reply = str(raw_reply)

    # Find which tools were called by scanning for AIMessages with tool_calls.
    tools_used: list[str] = []
    escalated: bool = False

    for msg in all_messages:
        if isinstance(msg, AIMessage) and msg.tool_calls:
            for tc in msg.tool_calls:
                tool_name = tc["name"]
                tools_used.append(tool_name)
                if tool_name == "escalate_to_human":
                    escalated = True

    # Extract ticket_id from ToolMessages (content of the tool result).
    ticket_id: str | None = None
    for msg in all_messages:
        if isinstance(msg, ToolMessage) and msg.name == "create_ticket":
            content_str = msg.content if isinstance(msg.content, str) else str(msg.content)
            match = re.search(r"INC\d+", content_str)
            if match:
                ticket_id = match.group()

    return {
        "reply": reply,
        "tools_used": list(dict.fromkeys(tools_used)),  # deduplicate, preserve order
        "ticket_id": ticket_id,
        "escalated": escalated,
    }
