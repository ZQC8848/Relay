"""The language model behind a Liaison.

Four narrow jobs, each with a typed result, so the surrounding code can check the output
instead of trusting it:

    summarize   a finished session -> the four-part summary
    sufficient  is this evidence enough to answer, or should retrieval go a rung deeper
    compose     question + evidence -> {"claim", "citations"}
    supports    does this commit implement this claim

MockModel does all four with fixed rules. It is offline and deterministic, so scenarios
and CI run without a key or a bill, and it is the baseline the real model is compared to.
"""
import re
from typing import Protocol

from .text import sentences, terms

SECTIONS = ("goal", "decisions", "changes", "open")

_DECISION = re.compile(r"\b(decid\w+|decision|chose|choosing|going with|go with|settl\w+|switch\w*|agreed|will use|instead of|rejected|revert\w*|rolled back|lowered|raised|enabled|disabled|moved)\b", re.I)
_OPEN = re.compile(r"\b(could|might|maybe|later|todo|open question|not yet|not now|still need|unclear|revisit|park\w*|no decision|undecided|worth trying)\b", re.I)
_CHANGE = re.compile(r"^(Edit|Write|MultiEdit|NotebookEdit)\b|\bgit (commit|revert|merge)\b")


class Model(Protocol):
    name: str

    async def summarize(self, owner: str, turns: list[dict]) -> dict: ...
    async def sufficient(self, question: str, evidence: list[dict]) -> bool: ...
    async def compose(self, owner: str, question: str, evidence: list[dict], problems: list[str]) -> dict: ...
    async def supports(self, question: str, claim: str, commit: dict) -> bool: ...


class MockModel:
    name = "mock"

    async def summarize(self, owner: str, turns: list[dict]) -> dict:
        """Extractive: every item is a sentence somebody wrote, with the turn it came from."""
        out: dict = {"goal": None, "decisions": [], "changes": [], "open": []}
        for t in turns:
            if t["role"] == "user" and out["goal"] is None and t["text"].strip():
                out["goal"] = {"text": (sentences(t["text"]) or [t["text"].strip()])[0][:300], "turn": t["turn"]}
            for s in sentences(t["text"]):
                # Undecided wins: "we could switch later" is an open item, not a decision.
                if _OPEN.search(s):
                    out["open"].append({"text": s[:300], "turn": t["turn"]})
                elif _DECISION.search(s):
                    out["decisions"].append({"text": s[:300], "turn": t["turn"]})
            for tool in t.get("tools", []):
                if _CHANGE.search(tool):
                    out["changes"].append({"text": tool[:300], "turn": t["turn"]})
        return out

    async def compose(self, owner: str, question: str, evidence: list[dict], problems: list[str]) -> dict: ...
    async def supports(self, question: str, claim: str, commit: dict) -> bool: ...


class MockModel:
    name = "mock"

    async def summarize(self, owner: str, turns: list[dict]) -> dict:
        """Extractive: every item is a sentence somebody wrote, with the turn it came from."""
        out: dict = {"goal": None, "decisions": [], "changes": [], "open": []}
        for t in turns:
            if t["role"] == "user" and out["goal"] is None and t["text"].strip():
                out["goal"] = {"text": (sentences(t["text"]) or [t["text"].strip()])[0][:300], "turn": t["turn"]}
            for s in sentences(t["text"]):
                # Undecided wins: "we could switch later" is an open item, not a decision.
                if _OPEN.search(s):
                    out["open"].append({"text": s[:300], "turn": t["turn"]})
                elif _DECISION.search(s):
                    out["decisions"].append({"text": s[:300], "turn": t["turn"]})
            for tool in t.get("tools", []):
                if _CHANGE.search(tool):
                    out["changes"].append({"text": tool[:300], "turn": t["turn"]})
        return out

    async def sufficient(self, question: str, evidence: list[dict]) -> bool:
        # One piece of evidence shares at least two content words with the question and covers most of it.
        return any(e["score"] >= 2 and e["coverage"] >= 0.6 for e in evidence)

    async def compose(self, owner: str, question: str, evidence: list[dict], problems: list[str]) -> dict:
        top = evidence[0]
        return {"claim": top["text"], "citations": [_cite(top)]}

    async def supports(self, question: str, claim: str, commit: dict) -> bool:
        subject = terms(commit["subject"])
        shared = subject & (terms(question) | terms(claim))
        return len(shared) >= 2 and len(shared) / max(1, len(subject)) >= 0.5


def _cite(e: dict) -> dict:
    if e.get("commit"):
        return {"commit": e["commit"], "quote": e["text"][:200]}
    return {"session": e["session"], "turn": e["turn"], "quote": e["text"][:200]}


def make_model(name: str) -> Model:
    if name == "mock":
        return MockModel()
    if name.startswith("vertex:"):
        from .vertex import VertexModel

        return VertexModel(name.split(":", 1)[1])
    raise ValueError(f"unknown model {name!r}; use 'mock' or 'vertex:<model id>'")
