"""The smallest end-to-end run of the local stack: clock, presence, posts, and questions
asked through the hub's A2A gateway.

Needs `docker compose up --build -d` (or tools/demo/up-local.sh) and the Liaison virtualenv:

    liaison/.venv/bin/python tools/demo/minimal_scenario.py

It moves the hub clock, so it resets the clock when it finishes.
"""
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

import httpx
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.types import Message, Part, Role, SendMessageRequest, TaskState

HUB = os.environ.get("HUB", "http://127.0.0.1:8780")
ADMIN = os.environ.get("ADMIN_TOKEN", "relay-local-admin-token-not-a-secret-0000")
SEED = json.loads((Path(__file__).parent / "seed.json").read_text())
TOKEN = {m["name"]: m["token"] for m in SEED["members"]}
WS = SEED["workspaces"][0]["id"]
# Every question goes to the hub's gateway path for the member; nobody calls a Liaison directly.
IDS = {m["name"]: m["id"] for m in SEED["members"]}
TIMEOUT = 20
if os.environ.get("DEMO_STATE"):  # the same checks against the deployed stack (tools/demo/cloud.py check)
    _state = json.loads(Path(os.environ["DEMO_STATE"]).read_text())
    HUB, WS, TIMEOUT = _state["hub"], _state["workspace"], 180
    TOKEN = {name: m["token"] for name, m in _state["members"].items()}
    IDS = {name: m["id"] for name, m in _state["members"].items()}
LIAISONS = {name: f"{HUB}/a2a/{WS}/{member}" for name, member in IDS.items()}
# question, text the answer must contain, status label, and the owner's last sync (the "as of" time)
QUESTIONS = {
    "Alice": ("Did the viewer move to WebGPU?", "WebGPU", "landed", "2026-12-08T17:31"),
    "Bo": ("What did Bo decide about caching splat tiles?", "Redis with a 15 minute TTL", "landed", "2026-12-08T06:06"),
    "Kai": ("Does training use SH degree 3?", "SH degree", "reversed", "2026-12-08T10:21"),
}
results: list[bool] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


async def hub(http, method, path, who=None, body=None, admin=False):
    token = ADMIN if admin else TOKEN[who] if who else None
    r = await http.request(method, HUB + path, json=body, headers={"x-qca2a-token": token} if token else {})
    return r.status_code, r.json()


async def presence(http):
    _, body = await hub(http, "GET", f"/ws/{WS}/members", "Alice")
    return {m["name"]: m["online"] for m in body["members"]}, {m["name"]: m["localTime"] for m in body["members"]}


async def ask(_http, url, question, who="Alice"):
    http = httpx.AsyncClient(timeout=TIMEOUT, headers={"x-qca2a-token": TOKEN[who]})
    card = await A2ACardResolver(http, url).get_agent_card()
    client = await create_client(card, client_config=ClientConfig(streaming=False, httpx_client=http))
    request = SendMessageRequest(
        message=Message(message_id=str(uuid.uuid4()), role=Role.ROLE_USER, parts=[Part(text=question)])
    )
    task = None
    async for event in client.send_message(request):
        if event.WhichOneof("payload") == "task":
            task = event.task
    return card, task


async def main() -> None:
    async with httpx.AsyncClient(timeout=TIMEOUT) as http:
        try:
            # Tuesday 18:00 UTC: 10:00 in Los Angeles, 02:00 in Shanghai, 19:00 in Berlin.
            status, _ = await hub(http, "POST", "/admin/clock", body={"set": "2026-12-08T18:00:00Z"}, admin=True)
            check("the hub clock can be set in demo mode", status == 200, str(status))
            online, local = await presence(http)
            check("at 18:00 UTC only Alice is in working hours",
                  online == {"Alice": True, "Bo": False, "Kai": False}, json.dumps(local))

            status, post = await hub(http, "POST", f"/ws/{WS}/posts", "Alice",
                                     {"type": "decision", "title": "Viewer moves to WebGPU", "to": ["Bo"]})
            check("Alice's post is stamped with the virtual time",
                  status == 200 and post["createdAt"].startswith("2026-12-08T18:00"), post.get("createdAt", ""))

            await hub(http, "POST", "/admin/clock", body={"advanceMinutes": 480}, admin=True)
            online, local = await presence(http)
            check("eight hours later only Bo is in working hours",
                  online == {"Alice": False, "Bo": True, "Kai": False}, json.dumps(local))

            _, inbox = await hub(http, "GET", f"/ws/{WS}/inbox", "Bo")
            titles = [p["title"] for p in inbox["unread"] if p["forMe"]]
            check("Bo starts his day with Alice's post addressed to him", titles == ["Viewer moves to WebGPU"], str(titles))
            _, mine = await hub(http, "GET", f"/ws/{WS}/inbox", "Alice")
            check("identities do not cross: the post is not in Alice's own inbox", mine["unread"] == [])

            for owner, url in LIAISONS.items():
                question, expected, status, synced = QUESTIONS[owner]
                # Asked by a teammate: a member's question to their own Liaison is a research
                # request and goes out to the team instead (tools/demo/research_scenario.py).
                card, task = await ask(http, url, question, who="Bo" if owner == "Alice" else "Alice")
                text = task.artifacts[0].parts[0].text if task and task.artifacts else ""
                check(f"through the hub, {owner}'s Liaison answers from {owner}'s sessions: {status}, cited, as of the last sync",
                      card.supported_interfaces[0].url == url and card.name == f"{owner}'s Liaison" and task.status.state == TaskState.TASK_STATE_COMPLETED
                      and expected in text and f"[{status}" in text and f"as of {synced}" in text and "sources:" in text, text[:140])

            _, task = await ask(http, LIAISONS["Bo"], "What did Kai change about the densification threshold?")
            text = task.artifacts[0].parts[0].text
            check("Bo's Liaison does not speak for Kai's sessions or commits", "0.0002" not in text and "no record" in text, text[:80])

            _, audit = await hub(http, "GET", f"/admin/audit?workspace={WS}", admin=True)
            routed = [e for e in audit["events"] if e.get("event") == "dispatched"]
            check("every question went through the hub and is in its audit log", len(routed) == 4, str(len(routed)))
        finally:
            await hub(http, "POST", "/admin/clock", body={"reset": True}, admin=True)

    print(f"\n{sum(results)}/{len(results)} passed")
    sys.exit(0 if results and all(results) else 1)


asyncio.run(main())
