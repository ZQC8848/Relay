"""Long-term memory and the scheduled jobs, end to end, on processes this script starts.

    1  Bo's sessions are uploaded through the hub to an empty Liaison that snapshots its store.
    2  Alice asks a question and gets a cited answer.
    3  The Liaison is killed and its disk deleted. A new one starts on an empty disk, restores
       the snapshot, and gives the same answer.
    4  The hub clock is moved to the end of Bo's working day in Shanghai. One tick: his
       Liaison writes the day's handoff, the hub publishes it and files the decisions as
       ledger proposals. Bo approves one; the team can read it.
    5  The clock is moved to the start of Alice's day in Los Angeles. One tick: her briefing
       lists the handoff.
    6  The Liaison is replaced once more. The ledger and the answer are unchanged.

Needs the Liaison virtualenv:   liaison/.venv/bin/python tools/demo/memory_scenario.py [--json out.json]
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
ADMIN = "memory-scenario-admin-token-not-a-secret-0"
WS = "ws_demo"
TOKEN = {"Alice": "qca.m_alice.memory-scenario-alice-00000", "Bo": "qca.m_bo.memory-scenario-bo-0000000"}
QUESTION = "What did Bo decide about caching splat tiles?"
results: list[bool] = []
record: dict = {}


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(http: httpx.Client, url: str) -> dict:
    for _ in range(150):
        try:
            r = http.get(url)
            if r.status_code == 200:
                return r.json()
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"{url} did not come up")


def main() -> None:
    hub_port, liaison_port = free_port(), free_port()
    hub, liaison = f"http://127.0.0.1:{hub_port}", f"http://127.0.0.1:{liaison_port}"
    work = Path(tempfile.mkdtemp(prefix="relay-memory-"))
    subprocess.run([sys.executable, str(ROOT / "tools/demo/build_demo.py"), "--out", str(work / "demo")], check=True, capture_output=True)
    manifest = json.loads((work / "demo/manifest.json").read_text())
    (work / "seed.json").write_text(json.dumps({
        "workspaces": [{"id": WS, "name": "Splatworks"}],
        "members": [{"id": "m_alice", "name": "Alice", "token": TOKEN["Alice"], "tz": "America/Los_Angeles", "hours": "09:00-18:00", "workspaces": [WS]},
                    {"id": "m_bo", "name": "Bo", "token": TOKEN["Bo"], "tz": "Asia/Shanghai", "hours": "09:00-18:00", "workspaces": [WS]}],
        "liaisons": [{"workspace": WS, "member": "m_bo", "url": f"{liaison}/", "token": "qcl.m_bo.memory-scenario-liaison-bo-00"}]}))
    http = httpx.Client(timeout=30)

    def call(method, path, who=None, body=None):
        r = http.request(method, hub + path, json=body, headers={"x-qca2a-token": TOKEN[who] if who else ADMIN})
        return r.status_code, r.json()

    def ask(who, text):
        body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": {"messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": text}]}}}
        task = call("POST", f"/a2a/{WS}/m_bo", who, body)[1].get("result", {}).get("task", {})
        return json.loads(next((a["parts"][0]["text"] for a in task.get("artifacts", []) if a.get("name") == "answer.json"), "{}"))

    disks = iter(work / f"disk-{n}" for n in range(1, 9))
    state = {"proc": None, "disk": None}

    def start_liaison() -> dict:
        """A new container: an empty disk of its own, and the address of the snapshot."""
        state["disk"] = next(disks)
        state["proc"] = subprocess.Popen([sys.executable, "-m", "relay_liaison"], cwd=ROOT / "liaison", stdout=subprocess.DEVNULL, env={
            **os.environ, "LIAISON_OWNER": "Bo", "HUB_URL": hub, "PORT": str(liaison_port), "LIAISON_STORE_DIR": str(state["disk"]),
            "LIAISON_REPO_DIR": str(work / "demo/repo"), "LIAISON_MODEL": "mock", "LIAISON_SNAPSHOT": f"file://{work / 'bucket'}"})
        return wait_for(http, f"{liaison}/health")

    def replace_liaison() -> dict:
        state["proc"].terminate()
        state["proc"].wait(timeout=10)
        shutil.rmtree(state["disk"])
        return start_liaison()

    hub_proc = subprocess.Popen(["node", "hub/src/server.js"], cwd=ROOT, stdout=subprocess.DEVNULL, env={
        **os.environ, "STORE": "memory", "DEMO_CLOCK": "1", "SEED_FILE": str(work / "seed.json"), "PORT": str(hub_port), "ADMIN_TOKEN": ADMIN, "PUBLIC_URL": hub})
    try:
        wait_for(http, f"{hub}/health")
        # Tuesday 07:00 UTC: 15:00 in Shanghai, Bo is at work. The scheduler notes where everyone is.
        call("POST", "/admin/clock", body={"set": "2026-12-08T07:00:00Z"})
        first = call("POST", "/admin/tick")[1]
        check("the first tick replays nothing", first["handoffs"] == [] and first["briefings"] == [])

        health = start_liaison()
        check("a new Liaison starts with nothing", health["sessions"] == 0 and health["snapshot"]["where"].endswith("/bucket/bo/store.tar.gz"))
        # 1  Bo's two days of sessions, uploaded the way his machine does it.
        uploaded = 0
        for path in sorted((work / "demo/stores/bo/sessions").glob("*.jsonl")):
            turns = [json.loads(line) for line in path.read_text().splitlines()]
            status, out = call("POST", f"/ws/{WS}/sessions", "Bo", {"session": path.stem, "turns": turns})
            uploaded += out.get("stored", 0) if status == 200 else 0
        health = http.get(f"{liaison}/health").json()
        check("each upload was copied out before it was acknowledged", uploaded > 0 and health["snapshot"]["saved"] == health["sessions"] and (work / "bucket/bo/store.tar.gz").exists(), f"{uploaded} turns, {health['snapshot']['saved']} snapshots")

        # 2, 3  The same question before and after the container is replaced.
        before = ask("Alice", QUESTION)
        check("Alice gets a cited answer", before.get("status") == "landed" and len(before.get("citations", [])) == 2, before.get("claim", ""))
        health = replace_liaison()
        check("the replacement restored the store from the snapshot", health["sessions"] == len(list((work / "demo/stores/bo/sessions").glob("*.jsonl"))) and not (work / "disk-1").exists(), f"{health['sessions']} sessions, last sync {health['last_sync']}")
        after = ask("Alice", QUESTION)
        check("the same question gets the same cited answer", after == before, json.dumps(after.get("citations")))
        record.update(question=QUESTION, before=before, after=after)

        # 4  18:00 in Shanghai.
        call("POST", "/admin/clock", body={"set": "2026-12-08T10:02:00Z"})
        tick = call("POST", "/admin/tick")[1]
        check("at the end of Bo's day one tick writes his handoff", [(h["member"], h["state"]) for h in tick["handoffs"]] == [("Bo", "published")], json.dumps(tick["handoffs"]))
        inbox = call("GET", f"/ws/{WS}/inbox", "Alice")[1]["unread"]
        post = call("GET", f"/ws/{WS}/posts/{inbox[0]['id']}", "Alice")[1] if inbox else {}
        sha = manifest["commits"]["b_redis"][:7]
        print("\n--- handoff ---\n" + post.get("body", "") + "\n")
        check("the handoff is in the hub, from Bo's Liaison, with the day's decision and its commit",
              post.get("type") == "handoff" and post.get("author") == "Bo's Liaison" and f"Redis with a 15 minute TTL. [landed in {sha}]" in post.get("body", ""))
        check("only that day is in it", "Memcached for the tile cache: it is already deployed" not in post.get("body", ""))
        pending = call("GET", f"/ws/{WS}/ledger?pending=1", "Bo")[1]["entries"]
        landed = next((e for e in pending if e.get("commit") == sha), None)
        check("the decisions are proposed to the ledger and visible to Bo alone", landed is not None and call("GET", f"/ws/{WS}/ledger", "Alice")[1]["entries"] == [], f"{len(pending)} proposal(s)")
        if landed:
            call("POST", f"/ws/{WS}/ledger/{landed['id']}", "Bo", {"decision": "approve"})
        ledger = call("GET", f"/ws/{WS}/ledger", "Alice")[1]["entries"]
        check("after Bo approves, the team reads it", [(e["member"], e.get("commit")) for e in ledger] == [("Bo", sha)], ledger[0]["text"] if ledger else "")
        check("a second tick does nothing more", call("POST", "/admin/tick")[1]["handoffs"] == [])

        # 5  09:00 in Los Angeles.
        call("POST", "/admin/clock", body={"set": "2026-12-08T17:01:00Z"})
        tick = call("POST", "/admin/tick")[1]
        briefing = call("GET", f"/ws/{WS}/briefing", "Alice")[1]
        print("--- briefing ---\n" + briefing.get("text", "") + "\n")
        check("at the start of Alice's day her briefing lists the handoff", [b["member"] for b in tick["briefings"]] == ["Alice"] and "Handoff from Bo, 2026-12-08" in briefing.get("text", ""))
        check("the hourly sweep ran with it", tick["sweep"] is not None)

        # 6  Once more.
        health = replace_liaison()
        again = ask("Alice", QUESTION)
        ledger_again = call("GET", f"/ws/{WS}/ledger", "Alice")[1]["entries"]
        check("after another replacement: same answer, ledger intact", again == before and ledger_again == ledger and health["sessions"] > 0)
        record.update(handoff=post.get("body"), briefing=briefing.get("text"), ledger=ledger, checks={"passed": sum(results), "total": len(results)})
        if "--json" in sys.argv:
            Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(record, indent=1))
    finally:
        for proc in (state["proc"], hub_proc):
            if proc:
                proc.terminate()
        shutil.rmtree(work, ignore_errors=True)
    print(f"\n{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
