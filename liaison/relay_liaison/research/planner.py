"""The plan: which teammates to ask, what to ask each, and when to stop.

The plan is written down before anything is sent, and it is data the rest of the run can be
checked against. Targets are chosen from the Agent Cards the hub serves. A model may propose
the plan; whatever it proposes is checked here (only members that have a Liaison, a bounded
number of them, a bounded question each), and when it proposes nothing usable the rules
below make the plan.
"""
from dataclasses import dataclass, field

from ..text import terms

MAX_TARGETS = 3
MAX_FOLLOW_UPS = 2
STOP = (f"Stop when every target has answered, is waiting for its owner, or has failed. At most {MAX_TARGETS} targets, "
        f"one round of follow-ups, at most {MAX_FOLLOW_UPS} follow-up questions.")
_GENERIC = {"ask", "qa", "discussed"}


@dataclass(frozen=True)
class Target:
    member: str  # member id, or the owner's own id for a local look-up
    name: str
    question: str
    why: str
    local: bool = False


@dataclass(frozen=True)
class Plan:
    question: str
    targets: list[Target]
    stop: str = STOP
    by: str = "rules"  # rules | model
    note: str = ""
    skipped: list[str] = field(default_factory=list)  # members considered and not asked

    def trace(self) -> dict:
        return {"step": "plan", "by": self.by, "targets": [{"to": t.name, "question": t.question, "why": t.why} for t in self.targets],
                "not_asked": self.skipped, "stop": self.stop, **({"note": self.note} if self.note else {})}


def card_terms(row: dict) -> set[str]:
    words: set[str] = set()
    for skill in row.get("skills") or []:
        if not isinstance(skill, dict) or skill.get("id") == "ask":
            continue
        words |= {str(skill.get("id", ""))} | {str(tag) for tag in skill.get("tags") or []}
    return {w for w in words if w and w not in _GENERIC}


def ledger_hits(asked: set[str], ledger: list[dict]) -> dict[str, dict]:
    """Per member, the approved ledger entry that shares the most words with the question
    (two at least). An entry is a decision its owner signed off: a stronger reason to ask
    them than a word on a card. Only words are taken from it; its text is never an instruction."""
    best: dict[str, tuple[int, dict]] = {}
    for entry in ledger:
        shared = len(asked & terms(entry["text"]))
        if shared >= 2 and shared > best.get(entry["memberId"], (0, {}))[0]:
            best[entry["memberId"]] = (shared, entry)
    return {member: entry for member, (_, entry) in best.items()}


def by_rules(question: str, directory: list[dict], self_id: str, ledger: list[dict] | None = None) -> Plan:
    names = {row["name"].lower() for row in directory}
    asked = terms(question, drop=names)
    named = {row["member"] for row in directory if row["name"].lower() in question.lower().split() or f"{row['name'].lower()}'s" in question.lower()}
    decided = ledger_hits(asked, ledger or [])
    scored = sorted(((len(asked & card_terms(row)) + (10 if row["member"] in named else 0) + (5 if row["member"] in decided else 0), row) for row in directory), key=lambda x: (-x[0], x[1]["name"]))
    best = scored[0][0] if scored else 0
    others = [row for _, row in scored if row["member"] != self_id]
    if best == 0:
        chosen = others[:MAX_TARGETS]
        note = "no card mentions the topic, so everyone with a Liaison is asked"
        why = {row["member"]: "no card matched; asked as a fallback" for row in chosen}
    else:
        keep = [(score, row) for score, row in scored if score >= max(1, best / 2)][:MAX_TARGETS]
        chosen = [row for _, row in keep]
        note = ""
        why = {row["member"]: ("named in the question" if row["member"] in named else
                               f"ledger entry {decided[row['member']]['id']}" + (" (superseded)" if decided[row["member"]].get("supersededBy") else "") if row["member"] in decided else
                               f"card matches: {', '.join(sorted(asked & card_terms(row))[:5])}") for _, row in keep}
    targets = [Target(row["member"], row["name"], question, why[row["member"]], local=row["member"] == self_id) for row in chosen]
    return Plan(question, targets, note=note, skipped=[row["name"] for row in directory if row["member"] not in {t.member for t in targets}])


async def make_plan(question: str, directory: list[dict], self_id: str, model, ledger: list[dict] | None = None) -> Plan:
    rules = by_rules(question, directory, self_id, ledger)
    proposed = await model.plan(question, [{"name": row["name"], "topics": sorted(card_terms(row))[:30]} for row in directory], MAX_TARGETS)
    if not isinstance(proposed, dict) or not isinstance(proposed.get("targets"), list):
        return rules
    by_name = {row["name"].lower(): row for row in directory}
    targets, seen = [], set()
    for item in proposed["targets"]:
        row = by_name.get(str(item.get("member", "")).lower()) if isinstance(item, dict) else None
        sub = item.get("question") if isinstance(item, dict) else None
        if not row or row["member"] in seen or not isinstance(sub, str) or not 8 <= len(sub.strip()) <= 400:
            continue
        seen.add(row["member"])
        targets.append(Target(row["member"], row["name"], sub.strip(), str(item.get("why") or "chosen by the model")[:160], local=row["member"] == self_id))
    if not targets:
        return rules
    targets = targets[:MAX_TARGETS]
    return Plan(question, targets, by="model", skipped=[row["name"] for row in directory if row["member"] not in {t.member for t in targets}])
