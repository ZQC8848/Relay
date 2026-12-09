"""The Researcher end to end, on the story where Kai overturns a decision of Bo's.

Alice asks her own Liaison one question. Her Liaison plans, asks Bo's and Kai's Liaisons
through the hub, finds that Bo's answer was overtaken in git, asks Bo once more, and
reports the newest conclusion. A second question shows an answer that has to wait for its
owner and is delivered later.

Needs the stack with the conflict story and the Liaison virtualenv:

    DEMO_STORY=conflict tools/demo/up-local.sh
    liaison/.venv/bin/python tools/demo/research_scenario.py [--json out.json]
"""
import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx

HUB = os.environ.get("HUB", "http://127.0.0.1:8780")
ADMIN = os.environ.get("ADMIN_TOKEN", "relay-local-admin-token-not-a-secret-0000")
SEED = json.loads((Path(__file__).parent / "seed.json").read_text())
TOKEN = {m["name"]: m["token"] for m in SEED["members"]}
ID = {m["name"]: m["id"] for m in SEED["members"]}
WS = SEED["workspaces"][0]["id"]
TIMEOUT = None
if os.environ.get("DEMO_STATE"):  # the same checks against the deployed stack (tools/demo/cloud.py check)
    _state = json.loads(Path(os.environ["DEMO_STATE"]).read_text())
    HUB, WS = _state["hub"], _state["workspace"]
    TOKEN = {name: m["token"] for name, m in _state["members"].items()}
    ID = {name: m["id"] for name, m in _state["members"].items()}
    TIMEOUT = 300
QUESTION = "What precision do splat positions have in the export format?"
results: list[bool] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def call(http, method, path, who=None, body=None, admin=False):
    r = http.request(method, HUB + path, json=body, headers={"x-qca2a-token": ADMIN if admin else TOKEN[who]})
    return r.status_code, r.json()


def ask(http, who, to, text):
    body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": {"messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": text}]}}}
    _, out = call(http, "POST", f"/a2a/{WS}/{ID[to]}", who, body)
    return out.get("result", {}).get("task") or out


def artifact(task, name):
    return next((" ".join(p["text"] for p in a["parts"]) for a in task.get("artifacts", []) if a.get("name") == name), "")


def main() -> None:
    http = httpx.Client(timeout=TIMEOUT or 120)
    # After the last event of the story (Kai's commit at 09:40 UTC on the 9th).
    call(http, "POST", "/admin/clock", body={"set": "2026-12-09T18:00:00Z"}, admin=True)
    try:
        # Every Liaison publishes what it can answer about; wait until the cards are there.
        cards = {}
        for _ in range(30):
            _, body = call(http, "GET", f"/ws/{WS}/liaisons", "Alice")
            cards = {row["name"]: [s["id"] for s in row.get("skills", [])] for row in body["liaisons"]}
            if all("ask" in ids for ids in cards.values()) and len(cards) == 3:
                break
            time.sleep(1)
        check("each Liaison published its areas to its Agent Card", "export" in cards.get("Bo", []) and "export" in cards.get("Kai", []) and "export" not in cards.get("Alice", []), json.dumps(cards))

        # The premise: asked alone, Bo's Liaison still reports the overturned decision as landed.
        bo = json.loads(artifact(ask(http, "Alice", "Bo", QUESTION), "answer.json") or "{}")
        check("asked alone, Bo's Liaison reports 16 bits as landed", "16 bits" in bo.get("claim", "") and bo.get("status") == "landed", bo.get("claim", ""))

        task = ask(http, "Alice", "Alice", QUESTION)
        report = json.loads(artifact(task, "answer.json") or "{}")
        text = artifact(task, "answer")
        trace = report.get("trace", [])
        kinds = [s["step"] for s in trace]
        print("\n--- answer ---\n" + text + "\n--- trace ---")
        for s in trace:
            print("  " + json.dumps(s)[:300])
        print()
        check("the task completed", task.get("status", {}).get("state") == "TASK_STATE_COMPLETED")
        want = ["plan", "dispatch", "conflict", "follow-up", "revise"]
        order = [kinds.index(k) if k in kinds else -1 for k in want]
        check("the trace has plan, dispatch, conflict, follow-up, revise, in that order", -1 not in order and order == sorted(order), " ".join(kinds))
        plan = trace[0] if trace else {}
        check("the plan names Bo and Kai from their cards, with a stop condition", [t["to"] for t in plan.get("targets", [])] == ["Bo", "Kai"] and "follow-up" in plan.get("stop", ""))
        conflict = next((s for s in trace if s["step"] == "conflict"), {})
        check("the conflict is Bo's commit overtaken by Kai's on the same file", conflict.get("member") == "Bo" and conflict.get("author") == "Kai" and conflict.get("paths") == ["export/format.yaml"])
        check("every reply was screened before use", kinds.count("screen") == 3 and all(s["verdict"] == "clean" for s in trace if s["step"] == "screen"))
        conclusion = report.get("conclusion") or {}
        check("the final answer reports the newest conclusion", conclusion.get("from") == "Kai" and "float32" in conclusion.get("claim", "") and text.startswith(conclusion.get("claim", "?")), conclusion.get("claim", ""))
        check("and says what it revised and why", "Revised: Bo's Liaison reported" in text and "after Bo's commit" in text)

        # What the hub saw: three sub-questions from Alice's Liaison, one hop down, all audited.
        _, audit = call(http, "GET", f"/admin/audit?workspace={WS}", admin=True)
        subs = [e for e in audit["events"] if e.get("stage") == "route" and e.get("from") == ID["Alice"] and e.get("to") != ID["Alice"]]
        _, mine = call(http, "GET", f"/ws/{WS}/tasks", "Alice")
        by_liaison = [t for t in mine["tasks"] if t["by"] == "your Liaison"]
        check("the hub owns the three sub-tasks and lists them for Alice", len(by_liaison) == 3 and sorted(t["to"] for t in by_liaison) == ["Bo", "Bo", "Kai"] and len(subs) >= 4, f"audited dispatches to teammates: {len(subs)}")

        # An answer that needs its owner: not waited for, delivered later.
        call(http, "PUT", f"/ws/{WS}/policy", "Kai", {"preset": "strict"})
        task2 = ask(http, "Alice", "Alice", "Does training use SH degree 3?")
        report2 = json.loads(artifact(task2, "answer.json") or "{}")
        waiting = report2.get("waiting", [])
        check("a target that needs approval is reported as waiting, not blocked on", task2.get("status", {}).get("state") == "TASK_STATE_COMPLETED" and [w["name"] for w in waiting] == ["Kai"], artifact(task2, "answer")[:160])
        if waiting:
            status, _ = call(http, "POST", f"/ws/{WS}/approvals/{waiting[0]['task']}", "Kai", {"decision": "approve"})
            _, unseen = call(http, "GET", f"/ws/{WS}/tasks?unseen=1", "Alice")
            late = [t for t in unseen["tasks"] if t["taskId"] == waiting[0]["task"]]
            check("once Kai approves, the answer is waiting for Alice's next session", status == 200 and len(late) == 1 and "SH degree" in late[0].get("answer", ""), (late[0].get("answer", "") if late else "")[:120])
        call(http, "PUT", f"/ws/{WS}/policy", "Kai", {"preset": "default"})

        if "--json" in sys.argv:
            Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps({"question": QUESTION, "answer": text, "report": report, "checks": {"passed": sum(results), "total": len(results)}}, indent=1))
    finally:
        call(http, "POST", "/admin/clock", body={"reset": True}, admin=True)
    print(f"\n{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
