"""The retrieval ladder. Evidence is looked for in the cheapest place first and the climb
stops at the first rung that is enough:

    1  summaries     the four-part summaries of finished sessions
    2  transcripts   the normalized turns themselves
    3  git           commit messages in the team repository

Search is word overlap on stemmed content words; see .ai/decisions/keyword-retrieval.md.
Every rung leaves a line in the trace, whether it found anything or not.
"""
from ..model import SECTIONS, Model
from ..store import SessionStore
from ..text import terms
from .repo import Repo

PER_RUNG = 3


def _rank(asked: set[str], items: list[dict]) -> list[dict]:
    scored = []
    for item in items:
        score = len(asked & terms(item["text"]))
        if score:
            scored.append({**item, "score": score, "coverage": score / len(asked)})
    # Most overlap first; among equals the more recent statement wins.
    scored.sort(key=lambda e: e.get("at", ""), reverse=True)
    scored.sort(key=lambda e: -e["score"])
    best = scored[0]["score"] if scored else 0
    top = [e for e in scored if e["score"] >= max(1, best - 1)]
    return list({_ref(e): e for e in reversed(top)}.values())[::-1][:PER_RUNG]


def _summary_items(store: SessionStore) -> list[dict]:
    items = []
    for summary in store.summaries():
        # "changes" lists tool calls; it is for digests, and a tool call is not a statement to quote.
        for section in (x for x in SECTIONS if x != "changes"):
            entries = summary.get(section) or []
            for entry in [entries] if isinstance(entries, dict) else entries:
                turn = store.turn(summary["session"], entry["turn"]) or {}
                # `source` is the turn the summary line was drawn from: what a quote must match.
                items.append({"rung": "summaries", "section": section, "session": summary["session"], "turn": entry["turn"], "text": entry["text"], "source": turn.get("text", ""), "at": turn.get("at", "")})
    return items


def _turn_items(store: SessionStore) -> list[dict]:
    return [{"rung": "transcripts", "session": t["session"], "turn": t["turn"], "text": t["text"], "at": t["at"]} for t in store.all_turns() if t["text"].strip()]


def _commit_items(repo: Repo, owner: str) -> list[dict]:
    return [{"rung": "git", "commit": c["sha"][:7], "text": c["subject"], "at": c["at"]} for c in repo.commits(author=owner)]


def _ref(e: dict) -> str:
    return f"commit {e['commit']}" if e.get("commit") else f"{e['session']}#{e['turn']}"


RUNGS = ("summaries", "transcripts", "git")


def search_rung(rung: str, query: str, owner: str, store: SessionStore, repo: Repo) -> list[dict]:
    """The best matches for `query` on one rung. Used when an agent, not `climb`, picks the rungs."""
    load = {"summaries": lambda: _summary_items(store), "transcripts": lambda: _turn_items(store), "git": lambda: _commit_items(repo, owner)}[rung]
    return _rank(terms(query, drop={owner.lower()}), load())


async def climb(question: str, owner: str, store: SessionStore, repo: Repo, model: Model) -> tuple[list[dict], list[dict]]:
    """Returns (evidence, trace). Evidence is best first and may be empty."""
    asked = terms(question, drop={owner.lower()})
    trace: list[dict] = []
    evidence: list[dict] = []
    for rung, load in (("summaries", lambda: _summary_items(store)), ("transcripts", lambda: _turn_items(store)), ("git", lambda: _commit_items(repo, owner))):
        hits = _rank(asked, load())
        # One entry per source; when a deeper rung matches the same turn better, it replaces the shallower one.
        best: dict[str, dict] = {}
        for e in evidence + hits:
            if _ref(e) not in best or e["score"] > best[_ref(e)]["score"]:
                best[_ref(e)] = e
        evidence = sorted(best.values(), key=lambda e: -e["score"])
        enough = await model.sufficient(question, evidence)
        trace.append({"step": rung, "terms": sorted(asked), "hits": [_ref(h) for h in hits], "sufficient": enough})
        if enough:
            break
    return evidence, trace
