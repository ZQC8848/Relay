"""Labels a claim by what the record shows, not by what the conversation says:

    landed          a commit implements it and that commit still stands
    reversed        it was abandoned: `git revert` undid it, or a later statement dropped it
    discussed_only  it was talked about and no commit carries it

The label is computed here from git and from the sessions. The model is asked one narrow
yes/no question per candidate commit (does this commit implement this claim) and nothing else.
"""
import re

from ..model import Model
from ..store import SessionStore
from ..text import terms
from .repo import Repo

# Phrasings that name the thing being given up. Group 1 is that thing.
_ABANDONED = [
    re.compile(r"\b(?:switch\w*|mov\w+|chang\w+|migrat\w+)\b[^.]{0,60}?\bfrom ([\w .+-]{2,40}?) to\b", re.I),
    re.compile(r"\binstead of ([\w .+-]{2,40}?)(?:[,.;:]|$| because| since)", re.I),
    re.compile(r"\b(?:dropp\w+|abandon\w+|revert\w*|rolled back|roll back|backed out|undo|undid|removed?|no longer (?:us\w+)?)\b (?:the |our )?([\w .+-]{2,40}?)(?:[,.;:]|$| because| since| after)", re.I),
]


def abandoned(text: str) -> list[str]:
    return [m.group(1) for pattern in _ABANDONED for m in pattern.finditer(text)]


async def verify(question: str, claim: str, cited: list[dict], owner: str, store: SessionStore, repo: Repo, model: Model) -> dict:
    """Returns {"status", "commits": [citations to add], "why"}."""
    asked = terms(question, drop={owner.lower()})
    sessions = {c["session"] for c in cited if "session" in c}
    cited_turns = [t for c in cited if "session" in c and (t := store.turn(c["session"], c["turn"]))]
    since = min((t["at"] for t in cited_turns), default="")

    # 1. Dropped in conversation: a statement at or after the cited one gives up the thing asked about.
    for t in sorted(store.all_turns(), key=lambda t: t["at"]):
        if t["at"] < since:
            continue
        for thing in abandoned(t["text"]):
            if terms(thing) & asked:
                return {"status": "reversed", "commits": [], "why": f"{t['session']}#{t['turn']} gives up \"{thing.strip()}\"", "by": {"session": t["session"], "turn": t["turn"]}}

    # 2. Commits: those made in the cited sessions, those cited directly, then the rest of the log.
    candidates: dict[str, dict] = {}
    for sha in [c["commit"] for c in cited if "commit" in c] + [sha for s in sessions for t in store.turns(s) for sha in t.get("commits", [])]:
        if (commit := repo.resolve(sha)):
            candidates.setdefault(commit["sha"], commit)
    for commit in repo.commits(author=owner):
        candidates.setdefault(commit["sha"], commit)

    # 2a. Undone in git: one of the owner's reverts took back a commit on the thing asked about.
    # This catches the answer that already describes the state after the revert.
    for undo in (c for c in candidates.values() if Repo.is_revert(c)):
        target = repo.reverted_target(undo)
        if target and len(terms(target["subject"]) & asked) >= 2:
            return {"status": "reversed", "why": f"commit {target['sha'][:7]} was reverted by {undo['sha'][:7]}",
                    "commits": [{"commit": target["sha"][:7], "quote": target["subject"]}, {"commit": undo["sha"][:7], "quote": undo["subject"]}]}

    # Only commits that share a word with the question or the claim are worth asking about.
    topic = asked | terms(claim)
    supporting = [c for c in candidates.values() if not Repo.is_revert(c) and terms(c["subject"]) & topic and await model.supports(question, claim, c)]
    if not supporting:
        return {"status": "discussed_only", "commits": [], "why": "no commit implements it"}
    standing = [c for c in supporting if not repo.reverted_by(c["sha"])]
    if standing:
        return {"status": "landed", "commits": [{"commit": c["sha"][:7], "quote": c["subject"]} for c in standing[:2]], "why": f"commit {standing[0]['sha'][:7]} implements it"}
    undo = repo.reverted_by(supporting[0]["sha"])
    return {"status": "reversed", "why": f"commit {supporting[0]['sha'][:7]} was reverted by {undo['sha'][:7]}",
            "commits": [{"commit": supporting[0]["sha"][:7], "quote": supporting[0]["subject"]}, {"commit": undo["sha"][:7], "quote": undo["subject"]}]}
