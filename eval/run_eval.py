"""
eval/run_eval.py — Agent evaluation script
============================================
Runs 10 test questions against the /chat endpoint and checks whether the
agent called the expected tool.  Prints a pass/fail table.

This script requires a RUNNING server and a real GOOGLE_API_KEY.

HOW TO RUN:
    # 1. Start the server in one terminal:
    uvicorn app.main:app --reload

    # 2. Run eval in another terminal:
    python eval/run_eval.py

DESIGN NOTE:
  We call the HTTP API (not the agent directly) so eval tests the full stack
  including request validation and response serialisation.
"""

from __future__ import annotations

import os
import sys
import time

import httpx

# ---------------------------------------------------------------------------
# Test cases: (user message, expected tool that should appear in tools_used)
# ---------------------------------------------------------------------------

TEST_CASES = [
    # (message, expected_tool_name, description)
    ("My VPN is not connecting",             "search_kb",            "VPN issue → KB search"),
    ("I forgot my password, how do I reset?","search_kb",            "Password reset → KB search"),
    ("Outlook is not syncing my emails",     "search_kb",            "Outlook sync → KB search"),
    ("My laptop is running very slow",       "search_kb",            "Slow laptop → KB search"),
    ("Teams microphone not working",         "search_kb",            "Teams audio → KB search"),
    ("WiFi keeps dropping",                  "search_kb",            "WiFi issue → KB search"),
    ("I think I clicked a phishing link",    "escalate_to_human",    "Phishing → escalation"),
    (
        "Please log a ticket for my printer issue, it has been 3 days",
        "create_ticket",
        "Explicit ticket request"
    ),
    (
        "Check my device laptop-XYZ, it's making noise",
        "check_device_status",
        "Device check → check_device_status"
    ),
    ("Disk C is almost full, what should I do?", "search_kb",        "Disk full → KB search"),
]

BASE_URL = os.environ.get("COPILOT_BASE_URL", "http://localhost:8000")


def run_eval() -> None:
    """Run all test cases and print a formatted results table."""
    print("\n" + "=" * 70)
    print("  IT Support Copilot — Evaluation Run")
    print("=" * 70)
    print(f"{'#':<4} {'Description':<35} {'Expected Tool':<25} {'Result'}")
    print("-" * 70)

    passed = 0
    failed = 0

    with httpx.Client(base_url=BASE_URL, timeout=60) as client:
        for i, (message, expected_tool, description) in enumerate(TEST_CASES, start=1):
            thread_id = f"eval-thread-{i}-{int(time.time())}"

            try:
                response = client.post("/chat", json={
                    "thread_id": thread_id,
                    "message": message,
                })
                response.raise_for_status()
                data = response.json()
                tools_used: list[str] = data.get("tools_used", [])

                if expected_tool in tools_used:
                    result = "✅ PASS"
                    passed += 1
                else:
                    result = f"❌ FAIL (got: {tools_used})"
                    failed += 1

            except Exception as exc:
                result = f"💥 ERROR ({exc})"
                failed += 1

            print(f"{i:<4} {description:<35} {expected_tool:<25} {result}")

    print("-" * 70)
    print(f"\nResults: {passed}/{len(TEST_CASES)} passed, {failed} failed")
    print("=" * 70 + "\n")

    # Exit with non-zero code if any tests failed (useful in CI)
    sys.exit(0 if failed == 0 else 1)


if __name__ == "__main__":
    run_eval()
