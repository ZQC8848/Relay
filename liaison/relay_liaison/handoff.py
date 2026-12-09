"""What a member's day held, for the handoff the hub publishes when their hours end.

The hub asks (`POST /handoff {since, until}`), this answers with structured items, and the
hub writes the text. Everything here comes from the owner's own record:

    decisions   from the session summaries, each with the turn it was said in and a status
                read from git by the same rule the Spokesperson uses for one commit: landed
                when the turn's commit is in the repository and stands, reversed when a
                later commit reverts it, discussed only when the turn made no commit
    open        what the summaries list as raised and not settled
    commits     the owner's commits in the window, from git

Sessions touched in the window are summarized first, idle or not: the owner is leaving.
"""
from .reconcile_time import when
from .retrieval.repo import Repo
from .spokesperson import Spokesperson


def _status(turn: dict, repo: Repo) -> tuple[str, str | None]:
    for sha in turn.get("commits") or []:
        commit = repo.resolve(sha) if repo.available else None
        if commit:
            return ("reversed" if repo.reverted_by(commit["sha"]) else "landed"), commit["sha"][:7]
    return "discussed_only", None


async def build(spokesperson: Spokesperson, since: str, until: str) -> dict:
    start, end = when(since), when(until)
    if not start or not end or end <= start:
        raise ValueError("since and until must be ISO times, since before until")
    store, repo, owner = spokesperson.store, spokesperson.repo, spokesperson.owner

    def inside(iso: str) -> bool:
        t = when(iso)
        return bool(t) and start < t <= end

    touched = [s for s in store.sessions() if any(inside(t["at"]) for t in store.turns(s))]
    for session in touched:
        turns = store.turns(session)
        summary = store.summary(session)
        if not summary or summary["through_turn"] < turns[-1]["turn"]:
            store.save_summary(session, {"session": session, "through_turn": turns[-1]["turn"], "at": turns[-1]["at"], **await spokesperson.model.summarize(owner, turns)})

    decisions, open_items = [], []
    for session in touched:
        summary = store.summary(session) or {}
        by_number = {t["turn"]: t for t in store.turns(session)}
        for kind, out in (("decisions", decisions), ("open", open_items)):
            for item in summary.get(kind) or []:
                turn = by_number.get(item.get("turn"))
                if not turn or not inside(turn["at"]):
                    continue
                row = {"text": item["text"], "session": session, "turn": turn["turn"], "at": turn["at"]}
                if kind == "decisions":
                    status, sha = _status(turn, repo)
                    row.update(status=status, **({"commit": sha} if sha else {}))
                out.append(row)
    commits = [{"sha": c["sha"][:7], "subject": c["subject"], "at": c["at"]} for c in (repo.commits(author=owner) if repo.available else []) if inside(c["at"])]
    return {"owner": owner, "since": since, "until": until, "sessions": len(touched), "decisions": decisions[:12], "open": open_items[:12], "commits": commits[:20]}
