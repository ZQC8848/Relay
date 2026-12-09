"""Citation checking. A citation is accepted only if its target exists and, when it carries
a quote, the target really contains that quote. Whatever wrote the answer (a model, or a
model that read something hostile) cannot cite its way past this."""
from ..store import SessionStore
from ..text import squash
from .repo import Repo


def check(citations: list, store: SessionStore, repo: Repo) -> tuple[list[dict], list[str]]:
    """Returns (the citations that hold, one problem line for each that does not)."""
    good, problems = [], []
    for c in citations if isinstance(citations, list) else []:
        if not isinstance(c, dict):
            problems.append("a citation is not an object")
            continue
        quote = c.get("quote")
        if quote is not None and (not isinstance(quote, str) or not quote.strip()):
            problems.append("a citation has an empty quote")
            continue
        if isinstance(c.get("commit"), str):
            commit = repo.resolve(c["commit"])
            if not commit:
                problems.append(f"commit {c['commit'][:40]} does not exist in the repository")
            elif quote and squash(quote) not in squash(repo.show(commit["sha"])):
                problems.append(f"commit {c['commit'][:12]} does not contain the quoted text")
            else:
                good.append({"commit": commit["sha"][:7], **({"quote": quote} if quote else {})})
        elif isinstance(c.get("session"), str) and isinstance(c.get("turn"), int):
            turn = store.turn(c["session"], c["turn"])
            if not turn:
                problems.append(f"session {c['session'][:60]} turn {c['turn']} does not exist")
            elif quote and squash(quote) not in squash(turn["text"]):
                problems.append(f"session {c['session'][:60]} turn {c['turn']} does not contain the quoted text")
            else:
                good.append({"session": c["session"], "turn": c["turn"], **({"quote": quote} if quote else {})})
        else:
            problems.append("a citation names neither a commit nor a session turn")
    return good, problems
