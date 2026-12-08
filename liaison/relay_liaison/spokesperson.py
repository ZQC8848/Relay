"""The Spokesperson role: answer an inbound question about the owner's work.

One answer is one pass through four steps, each of which can be inspected afterwards:

    retrieve   climb the ladder until the evidence is enough      retrieval/ladder.py
    compose    the model writes a claim and cites its sources     model.py
    check      every citation must exist and contain its quote    retrieval/citations.py
    verify     git and later sessions decide the status label     retrieval/git_verify.py

The model never decides what is true about the repository and never has the last word on
its own citations. An answer whose citations cannot be confirmed is retried once and then
withheld.

Disclosure in this stage is one rule: a raw transcript is shared only with the owner's
grant. The Liaison never waits for that grant itself. It ends the run asking for it; the
hub holds the task, and when the owner has decided the hub starts a new run that carries
the decision.
"""
import re
from dataclasses import dataclass, field

from .clock import Clock
from .model import Model
from .retrieval import citations as citation_check
from .retrieval.git_verify import verify
from .hermes_agent import HermesFailed
from .retrieval.ladder import climb, search_rung
from .retrieval.repo import Repo
from .store import SessionStore

RAW_SCOPE = "raw-transcript"
_RAW = re.compile(r"\b(?:raw|full|entire|verbatim)\b[^.?!]{0,40}\b(?:transcripts?|session logs?|logs?)\b|\btranscripts?\b", re.I)
MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class ApprovalNeeded:
    scope: str
    reason: str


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

    def to_json(self) -> dict:
        out = {"claim": self.claim, "status": self.status, "citations": self.citations, "as_of": self.as_of, "confidence": self.confidence, "withheld": self.withheld}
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
    def __init__(self, owner: str, store: SessionStore, repo: Repo, model: Model, clock: Clock, agent=None) -> None:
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

    async def answer(self, question: str, decision: dict | None = None) -> Answer | ApprovalNeeded:
        """`decision` is the owner's ruling as relayed by the hub: {"kind": "grant"|"deny", "scope": ...}."""
        wants_raw = bool(_RAW.search(question))
        granted = bool(decision) and decision.get("kind") == "grant" and decision.get("scope") == RAW_SCOPE
        if wants_raw and decision is None:
            return ApprovalNeeded(RAW_SCOPE, f"share {self.owner}'s raw session transcript with the asker")
        withheld = [RAW_SCOPE] if wants_raw and not granted else []

        await self.summarize_idle()
        as_of = self.store.last_sync() or await self.clock.now()
        if self.agent:
            evidence, trace = [], []
        else:
            evidence, trace = await climb(question, self.owner, self.store, self.repo, self.model)
            if not evidence:
                return Answer(f"I have no record of {self.owner} working on that.", "unknown", [], as_of, "low", withheld, trace)

        # Compose, then check the citations; one retry that tells the writer what was wrong.
        claim, cited, problems = "", [], []
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if self.agent:
                try:
                    draft, evidence, searches = await self.agent.research(self.owner, question, lambda rung, query: search_rung(rung, query, self.owner, self.store, self.repo), problems)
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
            if not isinstance(claim, str) or not claim.strip():
                problems = [*problems, "the answer has no claim"]
            trace.append({"step": "citations", "attempt": attempt, "accepted": len(cited), "problems": problems})
            if not problems and cited:
                break
        if problems or not cited:
            return Answer("I found related material but could not tie an answer to a source I can verify.", "unknown", [], as_of, "low", withheld, trace)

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
        return Answer(claim.strip()[:1200], ruling["status"], cited, as_of, confidence, withheld, trace, transcript, ruling["why"])
