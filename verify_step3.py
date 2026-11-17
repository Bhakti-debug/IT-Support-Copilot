"""
Script to execute and verify Step 3 with REAL Gemini calls.
Outputs all startup logs, raw JSON responses, retrieval results, and tickets.
"""
import asyncio
import json
import logging
import sys

# Configure logging to show timestamps and levels
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)

from httpx import ASGITransport, AsyncClient
from app.main import app
from app.kb import retrieve

async def main():
    print("=" * 60)
    print("STEP 3 VERIFICATION WITH REAL GEMINI CALLS")
    print("=" * 60)

    # 1. Start test client (triggers FastAPI lifespan -> startup logs & index build)
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        print("\n--- 1. SEMANTIC RETRIEVAL CHECK ---")
        query = "can't log in to my email"
        print(f"Query: '{query}'")
        results = retrieve(query, top_k=3)
        for i, r in enumerate(results, start=1):
            art = r["article"]
            score = r["score"]
            method = r["method"]
            print(f"  {i}. [{art.id}] {art.title}")
            print(f"     Score: {score:.4f} | Method: {method}")

        print("\n--- 2. CONVERSATION TURN A: 'My VPN is not connecting' (laptop-001) ---")
        resp_a = client.post(
            "/chat",
            json={
                "thread_id": "demo-1",
                "message": "My VPN is not connecting",
                "device_id": "laptop-001",
            },
        )
        print(f"Status Code: {resp_a.status_code}")
        raw_json_a = resp_a.json()
        print("Raw JSON response A:")
        print(json.dumps(raw_json_a, indent=2))

        print("\n--- 3. CONVERSATION TURN B: 'None of those steps worked, please log a ticket' ---")
        resp_b = client.post(
            "/chat",
            json={
                "thread_id": "demo-1",
                "message": "None of those steps worked, please log a ticket",
            },
        )
        print(f"Status Code: {resp_b.status_code}")
        raw_json_b = resp_b.json()
        print("Raw JSON response B:")
        print(json.dumps(raw_json_b, indent=2))

        print("\n--- 4. CONVERSATION TURN C: 'I think my account was hacked' ---")
        resp_c = client.post(
            "/chat",
            json={
                "thread_id": "demo-1",
                "message": "I think my account was hacked",
            },
        )
        print(f"Status Code: {resp_c.status_code}")
        raw_json_c = resp_c.json()
        print("Raw JSON response C:")
        print(json.dumps(raw_json_c, indent=2))

        print("\n--- 5. GET /tickets ---")
        resp_tickets = client.get("/tickets")
        print(f"Status Code: {resp_tickets.status_code}")
        tickets_data = resp_tickets.json()
        print("Tickets list:")
        print(json.dumps(tickets_data, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
