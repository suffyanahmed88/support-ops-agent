"""Plays the demo tickets against a running API, as two operators would.

Run it from ``backend/`` after ``python -m support_ops seed``, with the API running:

    uv run python scripts/walkthrough.py
"""

import argparse
import asyncio
import json

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedOK

PASSWORD = "demo-password"


async def login(http: httpx.AsyncClient, email: str) -> str:
    response = await http.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    response.raise_for_status()
    token: str = response.json()["access_token"]
    return token


async def watch(base_url: str, run_id: str, token: str, after: int = 0) -> tuple[int, str | None]:
    """Print events until the run ends or needs a person. Returns the cursor and approval id."""
    url = f"{base_url.replace('http', 'ws', 1)}/v1/runs/{run_id}/events/stream"
    async with connect(url) as websocket:
        await websocket.send(json.dumps({"token": token, "after": after}))
        try:
            async for message in websocket:
                event = json.loads(message)
                after = event["seq"]
                details = {
                    key: event["data"][key]
                    for key in ("tool", "outcome", "rule", "decision", "reason", "summary")
                    if event["data"].get(key)
                }
                print(f"  {after:>3}  {event['type']:<20} {json.dumps(details) if details else ''}")
                if event["type"] == "approval.requested":
                    return after, event["data"]["approval_id"]
        except ConnectionClosedOK:
            pass
    return after, None


async def main(base_url: str) -> None:
    async with httpx.AsyncClient(base_url=base_url, timeout=10) as http:
        agent = {"Authorization": f"Bearer {await login(http, 'agent@lantern.example')}"}
        approver_token = await login(http, "approver@lantern.example")
        approver = {"Authorization": f"Bearer {approver_token}"}

        tickets = (await http.get("/v1/tickets?status=open", headers=agent)).json()["items"]
        if not tickets:
            print("There are no open tickets. See the README for how to reset the demo.")
        for ticket in reversed(tickets):
            print(f"\n{ticket['subject']}")
            started = await http.post(f"/v1/tickets/{ticket['id']}/runs", headers=agent)
            started.raise_for_status()
            run_id = started.json()["id"]
            cursor, approval_id = await watch(base_url, run_id, approver_token)
            while approval_id:
                approval = (await http.get(f"/v1/approvals/{approval_id}", headers=agent)).json()
                # Approve refunds, reject anything else that was held.
                decision = "approve" if approval["tool_name"] == "issue_refund" else "reject"
                print(f"       -> the approver decides: {decision}")
                await http.post(
                    f"/v1/approvals/{approval_id}/decision",
                    json={"decision": decision},
                    headers=approver,
                )
                cursor, approval_id = await watch(base_url, run_id, approver_token, cursor)
            after = (await http.get(f"/v1/tickets/{ticket['id']}", headers=agent)).json()
            print(f"       ticket is now: {after['status']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8100")
    asyncio.run(main(parser.parse_args().url))
