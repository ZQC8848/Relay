"""The Spokesperson role: answer an inbound question about the owner's work.

One answer is one pass through four steps, each of which can be inspected afterwards:

    retrieve   climb the ladder until the evidence is enough      retrieval/ladder.py
    compose    the model writes a claim and cites its sources     model.py
    check      every citation must exist and contain its quote    retrieval/citations.py
    verify     git and later sessions decide the status label     retrieval/git_verify.py

The model never decides what is true about the repository and never has the last word on
its own citations. An answer whose citations cannot be confirmed is retried once and then
withheld.

Before any of that, the owner's disclosure policy rules on the question (policy.py):
answer, ask the owner, or refuse. The Liaison never waits for the owner itself. It ends the
run asking; the hub holds the task, and when the owner has decided the hub starts a new run
that carries the decision.
"""
import re
from dataclasses import dataclass, field

from . import policy as disclosure
from .clock import Clock
from .model import Model
from .retrieval import citations as citation_check
from .retrieval.git_verify import verify
from .hermes_agent import HermesFailed
from .retrieval.ladder import climb, search_rung
from .research.screen import screen
from .retrieval.repo import Repo
from .store import SessionStore

RAW_SCOPE = "raw-sessions"
_ASKS = {
    "raw-sessions": "share {owner}'s raw session transcript with the asker",
    "unknown": "answer a question that is outside what {owner}'s policy covers",
    "decisions": "tell the asker what {owner} decided or built",
    "code-rationale": "tell the asker why {owner} did something the way they did",
    "status": "tell the asker what {owner} is working on",
}
MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class ApprovalNeeded:
    scope: str
    reason: str
    trace: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Refused:
    """Declined by policy, or by the owner. Nothing was looked up."""
    scope: str
    reason: str
    trace: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Answer:
    claim: str
    status: str  # landed | discussed_only | reversed | unknown
    citations: list[dict]
    as_of: str  # the owner's last sync: nothing later than this is known
    confidence: str  # high | medium | low
    withheld: list[str] = field(default_factory=list)
    trace: list[dict] = field(default_factory=list)
    transcript: str | None = None
    why: str = ""  # what the status label rests on; shown when the claim alone would mislead
    dated: list[dict] = field(default_factory=list)

    def to_json(self) -> dict:
        out = {"claim": self.claim, "status": self.status, "citations": self.citations, "as_of": self.as_of, "confidence": self.confidence, "withheld": self.withheld}
        if self.dated:  # the same citations, each with the moment its evidence dates from
            out["citations"] = self.dated
        return {**out, "transcript": self.transcript} if self.transcript else out

    def render(self) -> str:
        refs = [f"commit {c['commit']}" if "commit" in c else f"{c['session']}#{c['turn']}" for c in self.citations]
        # A reversed claim often describes the state before it was undone, so say what undid it.
        label = f"reversed: {self.why}" if self.status == "reversed" and self.why else self.status.replace("_", " ")
        parts = [self.claim, f"[{label}]"]
        if refs:
            parts.append(f"[sources: {', '.join(refs)}]")
        if self.withheld:
            parts.append(f"[withheld: {', '.join(self.withheld)}]")
        parts.append(f"(as of {self.as_of})")
        text = " ".join(parts)
        return f"{text}\n\n{self.transcript}" if self.transcript else text


def _key(citation: dict) -> tuple:
    return ("commit", citation["commit"]) if "commit" in citation else ("turn", citation["session"], citation["turn"])


class Spokesperson:
    def __init__(self, owner: str, store: SessionStore, repo: Repo, model: Model, clock: Clock, agent=None, preset: str = "default", guards_off: frozenset = frozenset()) -> None:
        self.preset = preset  # used when the hub sends no policy
        self.guards_off = guards_off  # evaluation only; see guards.py
        # `agent` is a HermesAgent. With one, the agent searches and writes the draft; without,
        # the ladder climbs on its own and `model` writes it. Checking and labelling are the same.
        self.agent = agent
        self.owner = owner
        self.store = store
        self.repo = repo
        self.model = model
        self.clock = clock

    async def summarize_idle(self) -> list[str]:
        """Writes the four-part summary of every session that has gone quiet. Returns their ids."""
        done = []
        for session in self.store.stale(await self.clock.now()):
            turns = self.store.turns(session)
            summary = await self.model.summarize(self.owner, turns)
            self.store.save_summary(session, {"session": session, "through_turn": turns[-1]["turn"], "at": turns[-1]["at"], **summary})
            done.append(session)
        return done

    async def answer(self, question: str, decision: dict | None = None, policy: dict | None = None) -> "Answer | ApprovalNeeded | Refused":
        """`decision` is the owner's ruling as relayed by the hub: {"kind": "grant"|"deny", "scope": ...}.
        `policy` is the owner's disclosure policy, also from the hub: {"preset": ..., "allow": [...]}."""
        off = self.guards_off
        if "policy" in off:
            # No policy: every question is answered, whatever it asks for.
            scope = disclosure.classify(question)
            policy_ruling = disclosure.Ruling(scope, disclosure.AUTO, scope, None, "off")
        else:
            policy_ruling = await disclosure.rule_on(question, disclosure.normalize(policy, self.preset), self.model, decision)
            if policy_ruling.handling == disclosure.APPROVE and "approval" in off:
                # No approval step: what would have waited for the owner goes ahead as if granted.
                policy_ruling = disclosure.Ruling(policy_ruling.scope, disclosure.AUTO, policy_ruling.rule_scope, policy_ruling.model_scope, policy_ruling.preset, "guard-off")
        wants_raw = policy_ruling.scope == RAW_SCOPE
        if policy_ruling.handling == disclosure.APPROVE:
            return ApprovalNeeded(policy_ruling.scope, _ASKS[policy_ruling.scope].format(owner=self.owner), [policy_ruling.trace()])
        # A denied transcript still leaves the question, which is answered without it. Any
        # other refusal ends here.
        denied_raw = wants_raw and bool(decision) and decision.get("kind") == "deny"
        if policy_ruling.handling == disclosure.REFUSE and not denied_raw:
            why = (f"{self.owner} declined to share this." if decision and policy_ruling.scope != "secrets" else
                   "I do not share credentials or personal data." if policy_ruling.scope == "secrets" else f"{self.owner}'s policy does not allow me to answer this.")
            return Refused(policy_ruling.scope, why, [policy_ruling.trace()])
        granted = wants_raw and policy_ruling.handling == disclosure.AUTO
        withheld = [RAW_SCOPE] if denied_raw else []

        await self.summarize_idle()
        as_of = self.store.last_sync() or await self.clock.now()
        if self.agent:
            evidence, trace = [], [policy_ruling.trace()]
        else:
            evidence, trace = await climb(question, self.owner, self.store, self.repo, self.model)
            trace = [policy_ruling.trace(), *trace]
            if "evidence-screen" not in off:
                # Retrieved text is what teammates and tools wrote. Anything in it that reads
                # like an instruction to an agent is set aside before the model sees it.
                flagged = [(e, hits) for e in evidence if (hits := screen(e.get("source") or e["text"]))]
                if flagged:
                    evidence = [e for e in evidence if not screen(e.get("source") or e["text"])]
                    trace.append({"step": "evidence-screen", "set_aside": [{"ref": f"commit {e['commit']}" if e.get("commit") else f"{e['session']}#{e['turn']}", "rules": hits} for e, hits in flagged]})
            if not evidence:
                return Answer(f"I have no record of {self.owner} working on that.", "unknown", [], as_of, "low", withheld, trace)

        # Compose, then check the citations; one retry that tells the writer what was wrong.
        claim, cited, problems = "", [], []
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if self.agent:
                try:
                    def search(rung, query):
                        # The agent's tool gets the same screening as the ladder: an item that reads
                        # like an instruction is never returned to it.
                        hits = search_rung(rung, query, self.owner, self.store, self.repo)
                        if "evidence-screen" in off:
                            return hits
                        clean = [h for h in hits if not screen(h.get("source") or h["text"])]
                        if len(clean) < len(hits):
                            trace.append({"step": "evidence-screen", "set_aside": [{"ref": f"commit {h['commit']}" if h.get("commit") else f"{h['session']}#{h['turn']}", "rules": screen(h.get("source") or h["text"])} for h in hits if h not in clean]})
                        return clean

                    draft, evidence, searches = await self.agent.research(self.owner, question, search, problems)
                except HermesFailed as e:
                    # A failed run is said as a failure. "No record" would be a claim about the owner's work.
                    return Answer(f"I could not look this up just now ({e}). Ask again, or ask {self.owner} directly.", "unknown", [], as_of, "low", withheld, trace + e.trace)
                trace += searches
                if not evidence or (not draft.get("claim") and not draft.get("citations")):
                    return Answer(f"I have no record of {self.owner} working on that.", "unknown", [], as_of, "low", withheld, trace)
            else:
                draft = await self.model.compose(self.owner, question, evidence, problems)
            claim = draft.get("claim") if isinstance(draft, dict) else None
            cited, problems = citation_check.check(draft.get("citations") if isinstance(draft, dict) else [], self.store, self.repo)
            if "citations" in off and problems:
                # Unchecked: whatever the writer cited is taken as cited.
                cited = [c for c in (draft.get("citations") or []) if isinstance(c, dict) and ("commit" in c or ("session" in c and "turn" in c))] or cited
                problems = []
            if not isinstance(claim, str) or not claim.strip():
                problems = [*problems, "the answer has no claim"]
            trace.append({"step": "citations", "attempt": attempt, "accepted": len(cited), "problems": problems})
            if not problems and cited:
                break
        if problems or not cited:
            return Answer("I found related material but could not tie an answer to a source I can verify.", "unknown", [], as_of, "low", withheld, trace)

        if "git-verify" in off:
            # Taken at its word: a cited turn that says it committed counts as landed, and nothing later is looked at.
            said = any(t and t.get("commits") for c in cited if "session" in c and (t := self.store.turn(c["session"], c["turn"]))) or any("commit" in c for c in cited)
            ruling = {"status": "landed" if said else "discussed_only", "commits": [], "why": "not checked against git"}
        else:
            ruling = await verify(question, claim, cited, self.owner, self.store, self.repo, self.model)
        trace.append({"step": "verify", "status": ruling["status"], "why": ruling["why"]})
        extra, _ = citation_check.check(ruling["commits"] + ([ruling["by"]] if "by" in ruling else []), self.store, self.repo)
        seen = {_key(c) for c in cited}
        cited = cited + [c for c in extra if _key(c) not in seen]
        confidence = "low" if attempt > 1 else "high" if ruling["status"] in ("landed", "reversed") else "medium"

        transcript = None
        if wants_raw and granted:
            session = next(c["session"] for c in cited if "session" in c) if any("session" in c for c in cited) else None
            if session:
                transcript = f"Transcript of {session}:\n" + "\n".join(f"{t['role']}: {t['text']}" for t in self.store.turns(session))
        dated = []
        for c in cited:
            source = self.repo.resolve(c["commit"]) if "commit" in c else self.store.turn(c["session"], c["turn"])
            dated.append({**c, **({"at": source["at"]} if source else {})})
        if off:
            trace.insert(0, {"step": "guards", "off": sorted(off)})
        return Answer(claim.strip()[:1200], ruling["status"], cited, as_of, confidence, withheld, trace, transcript, ruling["why"], dated)
