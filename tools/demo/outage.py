"""Fault injection on the deployed demo: the hub is unreachable for ten minutes. Is any task lost?

    python3 tools/demo/outage.py [--seconds 600]

Before the outage: one question answered, one waiting for its owner's approval, and one sent
in the same second the hub is cut off. The outage is Cloud Run ingress set to `internal`:
every caller outside the project's network (people, the CLI, the Liaisons) is turned away.
At the end ingress is restored together with a new revision, so the hub that comes back is a
new process with nothing in memory. Then every task is read back and the waiting one is
approved. Writes eval/results/faults/hub-outage.json. Run a reset afterwards: this leaves
tasks and a strict policy behind in the demo workspace.
"""
import argparse
import json
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cloud import PROJECT, REGION, ROOT, admin_token, http, sh, state  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=600)
    args = ap.parse_args()
    s, admin = state(), admin_token()
    hub, ws, m = s["hub"], s["workspace"], s["members"]

    def rpc(who, to, method, params, timeout=180):
        status, out = http("POST", f"{hub}/a2a/{ws}/{m[to]['id']}", m[who]["token"], {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=timeout)
        return status, out

    def ask(who, to, text):
        status, out = rpc(who, to, "SendMessage", {"message": {"messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": text}]}})
        task = out.get("result", {}).get("task") if isinstance(out, dict) else None
        return {"http": status, "id": task and task["id"], "state": task and task["status"]["state"], "error": None if task else str(out)[:200]}

    def read(who, to, task_id):
        status, out = rpc(who, to, "GetTask", {"id": task_id}, timeout=60)
        return out.get("result", {}).get("status", {}).get("state") if status == 200 and isinstance(out, dict) else f"http {status}"

    def gcloud_hub(*flags):
        sh("gcloud", "run", "services", "update", "hub", f"--project={PROJECT}", f"--region={REGION}", "--quiet", *flags)

    def audit():
        return http("GET", f"{hub}/admin/audit?workspace={ws}&limit=1000", admin)[1]["events"]

    print("before: one answered, one waiting for its owner, one sent as the hub goes down")
    http("POST", f"{hub}/admin/clock", admin, {"set": "2026-12-08T18:00:00Z"})  # a moved clock must survive the restart too
    http("PUT", f"{hub}/ws/{ws}/policy", m["Kai"]["token"], {"preset": "strict"})
    answered = ask("Alice", "Bo", "What did Bo decide about caching splat tiles?")
    waiting = ask("Alice", "Kai", "Does training use SH degree 3?")
    racing = {}
    t = threading.Thread(target=lambda: racing.update(ask("Kai", "Alice", "Did the viewer move to WebGPU?")))
    seqs_before = [e["seq"] for e in audit()]
    clock_before = http("GET", f"{hub}/clock")[1]
    t.start()
    down_at = time.time()
    gcloud_hub("--ingress=internal")
    t.join()
    print(f"   answered={answered['state']} waiting={waiting['state']} racing={racing.get('state') or racing.get('error')}")

    probes, refused = [], None
    while time.time() - down_at < args.seconds:
        status, _ = http("GET", f"{hub}/health", timeout=20)
        probes.append(status)
        if refused is None:
            refused = ask("Alice", "Bo", "Is anyone there?")
        time.sleep(min(60, max(1, args.seconds - (time.time() - down_at))))
    print(f"during: /health answered {sorted(set(probes))} over {len(probes)} probes; a question asked meanwhile got http {refused['http']}")

    gcloud_hub("--ingress=all", f"--update-env-vars=OUTAGE_DRILL={int(down_at)}")
    up_at = time.time()
    for _ in range(30):
        if http("GET", f"{hub}/health", timeout=20)[0] == 200:
            break
        time.sleep(5)
    after = {"answered": read("Alice", "Bo", answered["id"]) if answered["id"] else None,
             "waiting": read("Alice", "Kai", waiting["id"]) if waiting["id"] else None,
             "racing": read("Kai", "Alice", racing["id"]) if racing.get("id") else None}
    _, pending = http("GET", f"{hub}/ws/{ws}/approvals", m["Kai"]["token"])
    still_pending = waiting["id"] in json.dumps(pending)
    approve_status, _ = http("POST", f"{hub}/ws/{ws}/approvals/{waiting['id']}", m["Kai"]["token"], {"decision": "approve"}, timeout=180) if waiting["id"] else (None, None)
    final_waiting = None
    for _ in range(24):
        final_waiting = read("Alice", "Kai", waiting["id"]) if waiting["id"] else None
        if final_waiting == "TASK_STATE_COMPLETED":
            break
        time.sleep(5)
    seqs_after = {e["seq"] for e in audit()}
    clock_after = http("GET", f"{hub}/clock")[1]
    lost = [k for k, v in {"answered": answered, "waiting": waiting, "racing": racing}.items() if v.get("id") and str(after[k]).startswith("http")]
    out = {
        "fault": "hub unreachable (Cloud Run ingress=internal), then replaced by a new revision",
        "seconds_down": round(up_at - down_at), "health_during": sorted(set(probes)), "probes": len(probes),
        "asked_during_outage": {"http": refused and refused["http"], "queued": bool(refused and refused["id"])},
        "before": {"answered": answered["state"], "waiting": waiting["state"], "racing": racing.get("state") or racing.get("error")},
        "after": after, "approval_still_pending_after": still_pending, "approve_http": approve_status, "waiting_after_approval": final_waiting,
        "audit_events_before": len(seqs_before), "audit_events_missing_after": len([q for q in seqs_before if q not in seqs_after]),
        "clock": {"before": clock_before, "after": clock_after},
        "tasks_lost": lost,
        "outcome": "no task lost" if not lost and final_waiting == "TASK_STATE_COMPLETED" else "see fields",
    }
    path = ROOT / "eval/results/faults/hub-outage.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
