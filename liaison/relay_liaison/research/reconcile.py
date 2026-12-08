"""Checking what came back, and correcting the summary when the answers do not hold together.

Three checks, none of which asks a model:

    citations   a cited commit must exist in this Liaison's own clone and contain its quote.
                A cited session turn is the teammate's private record; it cannot be checked
                from here and is reported as such.
    freshness   an answer is "as of" its owner's last upload. Commits by that owner after
                that moment mean the answer may be behind.
    agreement   an answer that says "landed" rests on a commit. If somebody else changed the
                same file afterwards, the answer describes a state that no longer exists.

The third is how the Researcher finds that Kai overturned Bo: not by comparing two
sentences, but by looking at who last changed the file both of them are talking about.
What follows a finding is one follow-up question and a revised conclusion, with the reason
written into the trace.
"""
from datetime import datetime, timezone

from ..retrieval.repo import Repo
from ..text import squash
from .planner import Target


def when(iso: str | None) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def day(iso: str | None) -> str:
    t = when(iso)
    return t.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if t else "an unknown time"


def check(answer: dict, repo: Repo) -> dict:
    """Verifies one completed answer in place. Returns the trace entry."""
    verified, problems, private = [], [], 0
    for c in answer["citations"]:
        if "commit" in c:
            commit = repo.resolve(c["commit"]) if repo.available else None
            if not repo.available:
                private += 1
            elif not commit:
                problems.append(f"commit {c['commit'][:12]} is not in the repository")
            elif c.get("quote") and squash(c["quote"]) not in squash(repo.show(commit["sha"])):
                problems.append(f"commit {c['commit'][:12]} does not contain the quoted text")
            else:
                verified.append({**commit, "paths": repo.paths(commit["sha"])})
        else:
            private += 1
    answer["commits"] = verified
    answer["problems"] = problems
    as_of = when(answer.get("as_of"))
    newer = [c for c in repo.commits(author=answer["name"]) if as_of and (t := when(c["at"])) and t > as_of] if repo.available else []
    answer["stale"] = [c["sha"][:7] for c in newer]
    return {"step": "check", "from": answer["name"], "commits_verified": len(verified), "not_checkable_here": private, "problems": problems,
            **({"stale": f"{len(newer)} commit(s) by {answer['name']} after the answer's as-of time", "newer_commits": answer["stale"]} if newer else {})}


def find_conflicts(answers: list[dict], repo: Repo) -> list[dict]:
    """Answers labelled landed whose commit was later overtaken by somebody else's change to the same file."""
    found = []
    for answer in answers:
        if answer["state"] != "completed" or answer.get("status") != "landed":
            continue
        for commit in answer.get("commits", []):
            if commit["author"].lower() != answer["name"].lower() or Repo.is_revert(commit):
                continue
            later = [c for c in repo.later_on(commit["sha"], commit["paths"]) if not repo.reverted_by(c["sha"])]
            if later and later[0]["author"].lower() != answer["name"].lower():
                by = later[0]
                paths = sorted(set(commit["paths"]) & set(repo.paths(by["sha"])))
                found.append({"member": answer["name"], "claim": answer["claim"], "commit": commit, "by": by, "paths": paths or commit["paths"]})
                break
    return found


def follow_up_for(conflict: dict, answers: list[dict], directory: list[dict], question: str) -> Target | None:
    """One targeted question per conflict: to the author of the later change if they were not
    asked yet, otherwise to the member whose answer was overtaken."""
    by, old = conflict["by"], conflict["commit"]
    rows = {row["name"].lower(): row for row in directory}
    heard = {a["name"].lower() for a in answers if a["state"] == "completed"}
    author = rows.get(by["author"].lower())
    if author and by["author"].lower() not in heard:
        text = f"{question} For context: commit {by['sha'][:7]} changed {conflict['paths'][0]} on {day(by['at'])}."
        return Target(author["member"], author["name"], text, f"made the later change to {conflict['paths'][0]} and was not asked")
    member = rows.get(conflict["member"].lower())
    if not member:
        return None
    text = (f"Has {member['name']} decided or changed anything about {conflict['paths'][0]} since {day(by['at'])}? "
            f"Commit {by['sha'][:7]} changed that file after commit {old['sha'][:7]}.")
    return Target(member["member"], member["name"], text, f"the answer rests on commit {old['sha'][:7]}, which commit {by['sha'][:7]} overtook")


def newest_evidence(answer: dict) -> datetime | None:
    """The latest moment any of an answer's evidence dates from."""
    times = [when(c["at"]) for c in answer.get("commits", [])] + [when(c.get("at")) for c in answer.get("citations", []) if "session" in c]
    times = [t for t in times if t]
    return max(times) if times else None


def resolve(conflict: dict, answers: list[dict], follow_ups: list[dict]) -> dict:
    """What to conclude about one conflict, and why. `resolved` is False when the overtaken
    member turns out to have something later still: then both are reported and nobody is picked."""
    by, old, member = conflict["by"], conflict["commit"], conflict["member"]
    changed = when(by["at"])
    later_word = next((f for f in follow_ups if f["name"].lower() == member.lower() and f["state"] == "completed"), None)
    newest = newest_evidence(later_word) if later_word else None
    if newest and changed and newest > changed:
        return {"resolved": False, "member": member, "reason": f"{member}'s Liaison points to something from {newest.strftime('%Y-%m-%d %H:%M UTC')}, after commit {by['sha'][:7]}; both are reported"}
    winner = next((a for a in [*follow_ups, *answers] if a["name"].lower() == by["author"].lower() and a["state"] == "completed" and a.get("status") != "unknown"), None)
    reason = f"commit {by['sha'][:7]} by {by['author']} changed {conflict['paths'][0]} on {day(by['at'])}, after {member}'s commit {old['sha'][:7]}"
    if later_word:
        reason += f"; asked again, {member}'s Liaison had nothing later"
    return {"resolved": True, "member": member, "superseded": {"claim": conflict["claim"], "commit": old["sha"][:7]}, "reason": reason,
            "claim": winner["claim"] if winner else f"Per git: {by['subject']}", "from": by["author"], "status": winner["status"] if winner else "landed",
            "citations": winner["citations"] if winner else [{"commit": by["sha"][:7], "quote": by["subject"]}], "as_of": winner.get("as_of") if winner else by["at"]}
