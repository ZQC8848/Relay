"""The Spokesperson role: answer an inbound question about the owner's work.

This is the skeleton. Retrieval is plain word overlap over markdown notes; ranking, git
verification and disclosure policy replace it later. What is already final is the shape
of an answer: text, the sources it rests on, and the time it was true as of.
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


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower())) - _STOP


class Spokesperson:
    def __init__(self, owner: str, notes_dir: Path, model: Model, clock: Clock) -> None:
        self.owner = owner
        self.notes_dir = notes_dir
        self.model = model
        self.clock = clock

    def _search(self, question: str, limit: int = 2) -> list[tuple[str, str]]:
        """Best-matching note lines as (citation, line), most overlap first, ties by path."""
        asked = _words(question)
        scored = []
        for path in sorted(self.notes_dir.rglob("*.md")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                overlap = len(asked & _words(line))
                if overlap:
                    scored.append((-overlap, f"{path.relative_to(self.notes_dir)}:{number}", line))
        scored.sort()
        return [(cite, line) for _, cite, line in scored[:limit]]

    async def answer(self, question: str) -> Answer:
        hits = self._search(question)
        text = await self.model.answer(self.owner, question, [line for _, line in hits])
        return Answer(text=text, citations=[cite for cite, _ in hits], as_of=await self.clock.now())
