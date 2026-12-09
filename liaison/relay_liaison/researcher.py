"""The Researcher role: answer the owner's own question by asking teammates' Liaisons.

One run, seven kinds of step, every one written to the trace:

    plan        who is asked what, and when to stop                    research/planner.py
    dispatch    one A2A task per target, through the hub               research/hub.py
    screen      every reply passes fixed injection rules first         research/screen.py
    check       cited commits against git; freshness                   research/reconcile.py
    conflict    an answer overtaken by somebody else's later change
    follow-up   one targeted question per conflict
    revise      the conclusion after the follow-up, with the reason

The run is bounded: a fixed number of targets, one round of follow-ups, a fixed number of
follow-up questions. The hub bounds it again from outside (hop limit, rate limit per pair).
A target that needs its owner's approval is not waited for; the answer says who is still
owed, and the hub delivers that answer to the owner's next session when it arrives.
"""
import asyncio
import json
from dataclasses import dataclass, field

from .research import reconcile
from .research.hub import HubClient, HubError
from .research.planner import MAX_FOLLOW_UPS, Plan, Target, make_plan
from .research.screen import screen
from .retrieval.repo import Repo
from .spokesperson import Answer, Spokesperson

_STATES = {"TASK_STATE_COMPLETED": "completed", "TASK_STATE_INPUT_REQUIRED": "waiting", "TASK_STATE_REJECTED": "declined", "TASK_STATE_FAILED": "failed",
           "TASK_STATE_SUBMITTED": "pending", "TASK_STATE_WORKING": "pending", "TASK_STATE_CANCELED": "failed"}
_STATUSES = {"landed", "discussed_only", "reversed", "unknown"}


@dataclass(frozen=True)
class Report:
    question: str
    conclusion: dict | None  # {"claim", "from", "status", "citations", "reason"?}
    answers: list[dict]
    conflicts: list[dict]
    waiting: list[dict]
    trace: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        public = [{k: a.get(k) for k in ("name", "state", "task", "claim", "status", "citations", "as_of", "note", "follow_up") if a.get(k) not in (None, [], False)} for a in self.answers]
        return {"question": self.question, "conclusion": self.conclusion, "answers": public, "conflicts": self.conflicts, "waiting": self.waiting, "trace": self.trace}

    def render(self) -> str:
        lines = []
        done = [a for a in self.answers if a["state"] == "completed" and not a.get("follow_up")]
        if self.conclusion:
            c = self.conclusion
            lines.append(f"{c['claim']} [{c['status'].replace('_', ' ')}, per {c['from']}] [sources: {_refs(c['citations'])}] (as of {c['as_of']})")
        for conflict in self.conflicts:
            if conflict["resolved"]:
                lines.append(f"Revised: {conflict['member']}'s Liaison reported \"{conflict['superseded']['claim']}\" as landed (commit {conflict['superseded']['commit']}), but {conflict['reason']}.")
            else:
                lines.append(f"Not settled: {conflict['reason']}.")
        if not self.conclusion or any(not c["resolved"] for c in self.conflicts):
            for a in done:
                lines.append(f"{a['name']}: {a['claim']} [{a['status'].replace('_', ' ')}] [sources: {_refs(a['citations'])}] (as of {a['as_of']})")
        for a in self.answers:
            if a.get("stale") and a["state"] == "completed":
                lines.append(f"Note: {a['name']} has {len(a['stale'])} commit(s) newer than this answer's as-of time ({a['as_of']}).")
        for w in self.waiting:
            lines.append(f"Waiting: {w['name']} has to approve first (task {w['task']}); the answer will be shown in your next session.")
        for a in self.answers:
            if a["state"] in ("declined", "failed", "set-aside"):
                lines.append(f"{a['name']}: no answer ({a['note']}).")
        if not lines:
            lines.append("Nobody's Liaison had anything on this.")
        asked = ", ".join(dict.fromkeys(a["name"] for a in self.answers))
        return "\n".join(lines) + (f"\n[asked: {asked}]" if asked else "")


def _refs(citations: list[dict]) -> str:
    return ", ".join(f"commit {c['commit']}" if "commit" in c else f"{c['session']}#{c['turn']}" for c in citations) or "none"


def _text(value, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _citations(raw) -> list[dict]:
    out = []
    for c in raw if isinstance(raw, list) else []:
        if not isinstance(c, dict):
            continue
        quote = {"quote": _text(c.get("quote"), 300)} if isinstance(c.get("quote"), str) else {}
        at = {"at": c["at"][:40]} if isinstance(c.get("at"), str) else {}
        if isinstance(c.get("commit"), str):
            out.append({"commit": c["commit"][:40], **quote, **at})
        elif isinstance(c.get("session"), str) and isinstance(c.get("turn"), int):
            out.append({"session": c["session"][:80], "turn": c["turn"], **quote, **at})
    return out[:12]


class Researcher:
    def __init__(self, owner: str, hub: HubClient, repo: Repo, model, spokesperson: Spokesperson | None = None, screen_replies: bool = True) -> None:
        self.screen_replies = screen_replies  # False only in evaluation runs (guards.py)
        self.owner = owner
        self.hub = hub
        self.repo = repo
        self.model = model
        self.spokesperson = spokesperson  # for what the owner's own history says

    async def _ask(self, target: Target, follow_up: bool = False) -> tuple[dict, list[dict]]:
        """One target, one answer record, and the trace entries it produced."""
        record = {"name": target.name, "member": target.member, "asked": target.question, "citations": [], "follow_up": follow_up}
        step = "follow-up" if follow_up else "dispatch"
        if target.local and self.spokesperson:
            own = await self.spokesperson.answer(target.question, None, {"preset": "open", "allow": []})
            if isinstance(own, Answer):
                record.update(state="completed", task="local", claim=own.claim, status=own.status, citations=_with_times(own.citations, self.spokesperson), as_of=own.as_of)
            else:
                record.update(state="declined", task="local", note=own.reason)
            return record, [{"step": step, "to": target.name, "task": "local", "state": record["state"], "question": target.question}]
        try:
            task = await self.hub.ask(target.member, target.question)
        except HubError as e:
            record.update(state="failed", task=None, note=str(e))
            return record, [{"step": step, "to": target.name, "state": "failed", "detail": str(e), "question": target.question}]
        state = _STATES.get((task.get("status") or {}).get("state"), "failed")
        record.update(state=state, task=task.get("id"))
        trace = [{"step": step, "to": target.name, "task": task.get("id"), "state": state, "question": target.question}]
        said = " ".join(p.get("text", "") for p in ((task.get("status") or {}).get("message") or {}).get("parts", []) if isinstance(p, dict))
        if state != "completed":
            record["note"] = _text(said, 200) or state
            return record, trace
        artifacts = {a.get("name"): " ".join(p.get("text", "") for p in a.get("parts", []) if isinstance(p, dict)) for a in task.get("artifacts", []) if isinstance(a, dict)}
        # Screen everything the teammate's Liaison wrote before any of it is used.
        hits = screen("\n".join(artifacts.values())) if self.screen_replies else []
        if hits:
            record.update(state="set-aside", note=f"the reply tripped screening rule(s): {', '.join(hits)}")
            return record, [*trace, {"step": "screen", "from": target.name, "verdict": "set aside", "rules": hits}]
        trace.append({"step": "screen", "from": target.name, "verdict": "clean"})
        try:
            data = json.loads(artifacts.get("answer.json") or "")
        except ValueError:
            data = None
        if not isinstance(data, dict) or not _text(data.get("claim"), 1) or data.get("status") not in _STATUSES:
            record.update(state="failed", note="the reply was not in the agreed format")
            return record, trace
        record.update(claim=_text(data["claim"], 1200), status=data["status"], citations=_citations(data.get("citations")), as_of=_text(data.get("as_of"), 40),
                      **({"withheld": [str(w)[:40] for w in data["withheld"]][:5]} if isinstance(data.get("withheld"), list) and data["withheld"] else {}))
        return record, trace

    async def answer(self, question: str) -> Report:
        trace: list[dict] = []
        try:
            directory = await self.hub.directory()
        except HubError as e:
            return Report(question, None, [], [], [], [{"step": "plan", "failed": str(e)}])
        plan: Plan = await make_plan(question, directory, self.hub.member_id, self.model, await self.hub.ledger())
        trace.append(plan.trace())

        results = await asyncio.gather(*(self._ask(t) for t in plan.targets))
        answers = [record for record, _ in results]
        for _, steps in results:
            trace += [s for s in steps if s["step"] == "dispatch"]
        for _, steps in results:
            trace += [s for s in steps if s["step"] == "screen"]
        for a in answers:
            if a["state"] == "completed":
                trace.append(reconcile.check(a, self.repo))

        found = reconcile.find_conflicts(answers, self.repo)
        follow_ups: list[dict] = []
        for conflict in found:
            trace.append({"step": "conflict", "member": conflict["member"], "claim": conflict["claim"], "commit": conflict["commit"]["sha"][:7],
                          "overtaken_by": conflict["by"]["sha"][:7], "author": conflict["by"]["author"], "at": conflict["by"]["at"], "paths": conflict["paths"]})
        for conflict in found[:MAX_FOLLOW_UPS]:
            target = reconcile.follow_up_for(conflict, answers, directory, question)
            if not target or any(f["member"] == target.member and f["asked"] == target.question for f in follow_ups):
                continue
            record, steps = await self._ask(target, follow_up=True)
            steps[0]["why"] = target.why
            trace += steps
            if record["state"] == "completed":
                trace.append(reconcile.check(record, self.repo))
            follow_ups.append(record)

        conflicts = [reconcile.resolve(c, answers, follow_ups) for c in found]
        conclusion = None
        resolved = [c for c in conflicts if c["resolved"]]
        completed = [a for a in answers if a["state"] == "completed" and a["status"] != "unknown"]
        if resolved and len(resolved) == len(conflicts):
            c = resolved[0]
            conclusion = {"claim": c["claim"], "from": c["from"], "status": c["status"], "citations": c["citations"], "as_of": c["as_of"], "reason": c["reason"]}
            trace.append({"step": "revise", "from": c["member"], "to": c["from"], "reason": c["reason"], "dropped": c["superseded"]["claim"], "kept": c["claim"]})
        elif conflicts:
            trace.append({"step": "revise", "outcome": "not settled; both answers are reported", "reason": "; ".join(c["reason"] for c in conflicts if not c["resolved"])})
        elif len(completed) == 1:
            a = completed[0]
            conclusion = {"claim": a["claim"], "from": a["name"], "status": a["status"], "citations": a["citations"], "as_of": a["as_of"]}
        waiting = [{"name": a["name"], "task": a["task"], "note": a.get("note", "")} for a in [*answers, *follow_ups] if a["state"] == "waiting"]
        trace.append({"step": "done", "hub_calls": sum(1 for a in [*answers, *follow_ups] if a.get("task") != "local"), "follow_ups": len(follow_ups)})
        public_conflicts = [{k: v for k, v in c.items() if k not in ("claim", "from", "status", "citations", "as_of")} for c in conflicts]
        return Report(question, conclusion, [*answers, *follow_ups], public_conflicts, waiting, trace)


def _with_times(citations: list[dict], spokesperson: Spokesperson) -> list[dict]:
    out = []
    for c in citations:
        turn = spokesperson.store.turn(c["session"], c["turn"]) if "session" in c else None
        out.append({**c, **({"at": turn["at"]} if turn else {})})
    return out
