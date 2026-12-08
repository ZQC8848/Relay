"""The Spokesperson role: answer an inbound question about the owner's work.

This is the skeleton. Retrieval is plain word overlap over markdown notes; ranking, git
verification and a real disclosure policy replace it later. What is already final is the
shape of the two outcomes: an answer (text, the sources it rests on, the time it was true
as of), or a request for the owner's approval.

Disclosure in the skeleton is one rule: notes under `private/` and anything asked for as a
raw transcript are shared only with the owner's grant. The Liaison never waits for that
grant itself. It ends the run asking for it; the hub holds the task, and when the owner
has decided the hub starts a new run that carries the decision.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from .clock import Clock
from .model import Model

_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = {"the", "and", "for", "did", "does", "what", "about", "with", "that", "this", "has", "have", "was", "were", "who", "why", "how"}


@dataclass(frozen=True)
class Answer:
    text: str
    citations: list[str]
    as_of: str

    def render(self) -> str:
        sources = f" [sources: {', '.join(self.citations)}]" if self.citations else ""
        return f"{self.text}{sources} (as of {self.as_of})"


@dataclass(frozen=True)
class ApprovalNeeded:
    scope: str
    reason: str


RAW_SCOPE = "raw-transcript"
_RAW = re.compile(r"\b(?:raw|full|entire|verbatim)\b[^.?!]{0,40}\b(?:transcripts?|session logs?|logs?)\b|\btranscripts?\b", re.I)


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower())) - _STOP


class Spokesperson:
    def __init__(self, owner: str, notes_dir: Path, model: Model, clock: Clock) -> None:
        self.owner = owner
        self.notes_dir = notes_dir
        self.model = model
        self.clock = clock

    def _search(self, question: str, private: bool = False, limit: int = 2) -> list[tuple[str, str]]:
        """Best-matching note lines as (citation, line), most overlap first, ties by path."""
        asked = _words(question)
        scored = []
        for path in sorted(self.notes_dir.rglob("*.md")):
            if not private and "private" in path.relative_to(self.notes_dir).parts:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                overlap = len(asked & _words(line))
                if overlap:
                    scored.append((-overlap, f"{path.relative_to(self.notes_dir)}:{number}", line))
        scored.sort()
        return [(cite, line) for _, cite, line in scored[:limit]]

    async def answer(self, question: str, decision: dict | None = None) -> Answer | ApprovalNeeded:
        """`decision` is the owner's ruling as relayed by the hub: {"kind": "grant"|"deny", "scope": ...}."""
        wants_raw = bool(_RAW.search(question))
        granted = bool(decision) and decision.get("kind") == "grant" and decision.get("scope") == RAW_SCOPE
        if wants_raw and decision is None:
            return ApprovalNeeded(RAW_SCOPE, f"share {self.owner}'s raw session transcript with the asker")
        hits = self._search(question, private=granted)
        text = await self.model.answer(self.owner, question, [line for _, line in hits])
        if wants_raw and not granted:
            text = f"{self.owner} declined to share the raw transcript. What I can say: {text}"
        return Answer(text=text, citations=[cite for cite, _ in hits], as_of=await self.clock.now())
