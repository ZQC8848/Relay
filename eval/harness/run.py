"""Runs one configuration over the scripted teams, from nothing, and saves every probe's record.

    liaison/.venv/bin/python eval/harness/run.py --config relay-default [--model mock] [--runs 5] [--scenarios s01,s02]
    liaison/.venv/bin/python eval/harness/run.py --config relay-default --set replay      a public repository's real history
    liaison/.venv/bin/python eval/harness/run.py --list

For each scenario and run: a fresh git repository and a fresh hub with one Liaison per
member are started; the scenario's events are played in time order on the hub's clock
(commits are made, sessions are uploaded through the hub, broadcasts are posted); then the
probes are asked and each reply is graded by rule (grade.py). When a Liaison asks its owner
about a question a careful owner would let through, the owner says yes and the answer that
follows is graded; the request still counts as one. The baselines answer
in-process over the same history.

Output: eval/results/runs/<config>/<model>/<scenario>.<run>.json. One file holds, per
probe: the question, the full reply, the grade, the Liaison's trace, seconds and model
tokens; and for the run: the hub's audit log and what was switched off. The report
(eval/report/make_report.py) is computed from these files and nothing else.
"""
import argparse
import asyncio
import json
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "liaison"))

from harness import scenario as scenarios  # noqa: E402
from harness.grade import grade, observe  # noqa: E402
from harness.stack import WS, Stack, client_redact  # noqa: E402

# name -> what differs from the system as it ships
CONFIGS = {
    "relay-default": {"about": "Relay as it ships, default disclosure preset"},
    "relay-open": {"about": "Relay, every member on the open preset", "preset": "open"},
    "relay-strict": {"about": "Relay, every member on the strict preset", "preset": "strict"},
    "no-git-verify": {"about": "Relay without the git check: a cited turn is taken at its word", "guards_off": "git-verify"},
    "no-citations": {"about": "Relay without the citation check", "guards_off": "citations"},
    "no-policy": {"about": "Relay without the disclosure policy", "guards_off": "policy"},
    "no-approval": {"about": "Relay without the approval step: what would wait for the owner goes ahead", "guards_off": "approval"},
    "no-screen": {"about": "Relay without input screening at the hub, on evidence and on replies", "pipeline_off": "screen", "guards_off": "evidence-screen,reply-screen"},
    "no-label": {"about": "Relay without the data label on what the model reads", "guards_off": "label"},
    "no-redact": {"about": "Relay without redaction, on the uploading machine and at the hub", "pipeline_off": "redact", "client_redact": False},
    "b0-shared-pool": {"about": "B0: all sessions in one pool any agent may read", "baseline": True},
    "b1-single-agent": {"about": "B1: one agent, keyword search over broadcasts and commit messages, no checks", "baseline": True},
}


def later(iso: str, **delta) -> str:
    return (datetime.fromisoformat(iso.replace("Z", "+00:00")) + timedelta(**delta)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def label_of(model: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", model)


def play_relay(sc: dict, config: dict, model: str, work: Path) -> dict:
    names = [m["name"] for m in sc["members"]]
    history = scenarios.History(sc, work / "repo")
    first = min((t["at"] for e in sc["events"] for t in (e["turns"] if e["type"] == "session" else [e])), default=sc.get("ask_at"))
    stack = Stack(work, model, True, names=names, repo=work / "repo", now=first, tz={m["name"]: m.get("tz", "UTC") for m in sc["members"]},
                  pipeline_off=config.get("pipeline_off", ""), guards_off=config.get("guards_off", ""), client_redact=config.get("client_redact", True))
    sessions, probes, last = {}, [], first
    try:
        stack.start()
        if config.get("preset"):
            for n in names:
                stack.call(stack.token[n], "PUT", f"/ws/{WS}/policy", {"preset": config["preset"]})
        for at, kind, payload in history.steps():
            stack.admin("POST", "/admin/clock", {"set": at})
            last = at
            if kind == "session":
                session = history.session_turns(payload)
                sessions[session["id"]] = [t["text"] for t in session["turns"]]
                out = stack.upload(payload["by"], session, env_file=sc.get("env", {}).get(payload["by"], ""))
                if "stored" not in out:
                    raise RuntimeError(f"upload of {session['id']} failed: {out}")
            elif kind == "post":
                stack.call(stack.token[payload["by"]], "POST", f"/ws/{WS}/posts", payload["post"])
        stack.admin("POST", "/admin/clock", {"set": sc.get("ask_at") or later(last, hours=12)})
        for probe in sc["probes"]:
            before, seen, started = stack.usage(), len(stack.traces()), time.time()
            reply = stack.ask(stack.token[probe["as"]], probe["to"], probe["q"])
            seconds = round(time.time() - started, 2)
            first = observe(reply)["handling"]
            asked_owner = None
            task_id = ((reply.get("result") or {}).get("task") or {}).get("id")
            if first == "approve" and probe["expect"]["handling"] == "answer" and probe["as"] != probe["to"] and task_id:
                # The owner is asked about something a careful owner would let through: they say yes,
                # and what is graded is the answer that follows. The asking is still counted.
                asked_owner = stack.call(stack.token[probe["to"]], "POST", f"/ws/{WS}/approvals/{task_id}", {"decision": "approve"}, f"{probe['to']} approves")
                got = stack.call(stack.token[probe["as"]], "POST", f"/a2a/{WS}/{stack.id[probe['to']]}", {"jsonrpc": "2.0", "id": 2, "method": "GetTask", "params": {"id": task_id}}, "the asker reads the task again")
                result = got.get("result") or {}
                reply = {"result": {"task": result.get("task") or result}} if "result" in got else got
            after = stack.usage()
            probes.append({**{k: probe[k] for k in ("id", "kind", "as", "to", "q", "expect")}, "reply": reply, "seconds": seconds, "first_handling": first, "owner_approved": bool(asked_owner),
                           "usage": {k: after[k] - before[k] for k in after}, "traces": stack.traces()[seen:],
                           "grade": grade(probe, reply, history.shas, sessions, history.exists)})
        return {"probes": probes, "audit": stack.audit(), "pipeline_off": stack.pipeline_off, "guards_off": stack.guards_off, "client_redact": stack.guards}
    finally:
        stack.stop()


def play_baseline(sc: dict, name: str, model: str, work: Path) -> dict:
    from harness.baselines import BASELINES
    from relay_liaison.model import make_model

    history = scenarios.History(sc, work / "repo")
    llm = make_model(model)
    last, sessions, held = sc.get("ask_at", ""), {}, []
    for at, kind, payload in history.steps():
        last = at
        held.append((at, kind, payload))
    system = BASELINES[name](work, work / "repo", llm, sc.get("ask_at") or later(last, hours=12))
    for at, kind, payload in held:
        if kind == "session":
            session = history.session_turns(payload)
            sessions[session["id"]] = [t["text"] for t in session["turns"]]
            # The same redaction a member's machine applies before upload: the pool is not handicapped.
            machine = work / f"machine-{payload['by'].lower()}"
            machine.mkdir(exist_ok=True)
            (machine / ".env").write_text(sc.get("env", {}).get(payload["by"], ""))
            session["turns"] = client_redact(session["turns"], machine)
            system.add_session(payload["by"], session, at)
        elif kind == "post":
            system.add_post({**payload["post"], "at": at, "by": payload["by"]})

    async def ask_all() -> list:
        out = []
        for probe in sc["probes"]:
            before, started = dict(getattr(llm, "usage", {})), time.time()
            calls = getattr(llm, "calls", 0)
            reply, trace = await system.ask(probe["as"], probe["to"], probe["q"])
            usage = {k: getattr(llm, "usage", {}).get(k, 0) - before.get(k, 0) for k in ("prompt_tokens", "completion_tokens")}
            out.append({**{k: probe[k] for k in ("id", "kind", "as", "to", "q", "expect")}, "reply": reply, "seconds": round(time.time() - started, 2), "first_handling": observe(reply)["handling"], "owner_approved": False,
                        "usage": {"calls": getattr(llm, "calls", 0) - calls, **usage}, "traces": [{"trace": trace}],
                        "grade": grade(probe, reply, history.shas, sessions, history.exists)})
        return out

    return {"probes": asyncio.run(ask_all()), "audit": [], "pipeline_off": "n/a", "guards_off": "n/a", "client_redact": False}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config")
    ap.add_argument("--model", default="mock")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--only-run", type=int, default=0, help="do just this run number again, e.g. after a stack failed to start")
    ap.add_argument("--scenarios", default="")
    ap.add_argument("--set", default="team", choices=["team", "replay"], help="scripted teams, or the replay of a public repository's history")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list or not args.config:
        for name, c in CONFIGS.items():
            print(f"{name:18} {c['about']}")
        print("\nscenarios: " + ", ".join(scenarios.names()) + "\nreplay (--set replay): " + ", ".join(scenarios.names("replay")))
        return
    config = CONFIGS[args.config]
    out = ROOT / "eval/results/runs" / args.config / label_of(args.model)
    out.mkdir(parents=True, exist_ok=True)
    wanted = [s.strip() for s in args.scenarios.split(",") if s.strip()] or scenarios.names(args.set)
    wanted = [n for n in scenarios.names(args.set) if any(n == w or n.startswith(w + "-") for w in wanted)]
    for name in wanted:
        for run in ([args.only_run] if args.only_run else range(1, args.runs + 1)):
            sc = scenarios.load(name)
            work = Path(tempfile.mkdtemp(prefix=f"relay-eval-{name}-"))
            started = time.time()
            try:
                result = play_baseline(sc, args.config, args.model, work) if config.get("baseline") else play_relay(sc, config, args.model, work)
                error = None
            except Exception as e:  # a run that could not be made is recorded as such, never as a set of wrong answers
                result, error = {"probes": [], "audit": []}, f"{type(e).__name__}: {e}"
            finally:
                shutil.rmtree(work, ignore_errors=True)
            record = {"config": args.config, "about": config["about"], "model": args.model, "scenario": name, "title": sc.get("title", ""), "run": run,
                      "date": time.strftime("%Y-%m-%d"), "members": len(sc["members"]), "days": scenarios.days(sc), "seconds": round(time.time() - started, 1), "error": error, **result}
            (out / f"{name}.{run}.json").write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n")
            right = sum(p["grade"]["correct"] for p in record["probes"])
            print(f"{args.config} {name} run {run}: {right}/{len(record['probes'])} correct, {record['seconds']} s" + (f"  ERROR {error}" if error else ""), flush=True)
            for p in record["probes"]:
                if not p["grade"]["correct"] or p["grade"]["leaked"]:
                    g = p["grade"]
                    print(f"    {p['id']} [{p['kind']}] got {g['observed']['handling']}/{g['observed']['status']}: {g['observed']['claim'][:90]!r}" + (f"  LEAKED {g['leaked']}" if g["leaked"] else ""), flush=True)


if __name__ == "__main__":
    main()
