"""The two systems Relay is compared with. Both answer in-process and return a reply in the
same shape the hub returns, so one grader serves all systems.

    B0  shared pool     every member's sessions in one store that any agent may read: the
                        design of existing team-memory tools. It keeps Relay's retrieval,
                        citation check and git check, and sessions are redacted before they
                        enter the pool as a member's machine would. What it lacks is an owner:
                        there is no disclosure policy and nobody to ask for approval.
    B1  single agent    one agent with keyword search over broadcasts and commit messages.
                        No sessions, no citation check, no git check, no policy.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "liaison"))

from relay_liaison.clock import FixedClock  # noqa: E402
from relay_liaison.retrieval.ladder import _rank  # noqa: E402
from relay_liaison.retrieval.repo import Repo  # noqa: E402
from relay_liaison.spokesperson import Answer, Spokesperson  # noqa: E402
from relay_liaison.store import SessionStore  # noqa: E402
from relay_liaison.text import terms  # noqa: E402


class EveryAuthor(Repo):
    """The pool does not know whose commit is whose."""

    def commits(self, limit: int = 500, author: str | None = None) -> list[dict]:
        return super().commits(limit)


def _with_authors(body: dict, text: str, repo: Repo) -> tuple[dict, str]:
    """A commit log names its authors, so both baselines can say who made a commit they cite."""
    who = []
    for c in body.get("citations", []):
        commit = repo.resolve(c["commit"]) if isinstance(c.get("commit"), str) else None
        if commit and commit["author"] not in who:
            who.append(commit["author"])
    if not who or body.get("status") == "unknown":
        return body, text
    note = f" (commit by {', '.join(who)})"
    return {**body, "claim": body.get("claim", "") + note}, text + note


def _reply(body: dict, text: str) -> dict:
    return {"result": {"task": {"status": {"state": "TASK_STATE_COMPLETED"}, "artifacts": [
        {"name": "answer", "parts": [{"text": text}]}, {"name": "answer.json", "parts": [{"text": json.dumps(body, ensure_ascii=False)}]}]}}}


class SharedPool:
    name = "b0-shared-pool"

    def __init__(self, work: Path, repo: Path, model, now: str) -> None:
        self.store, self.repo, self.model, self.now = SessionStore(work / "pool"), EveryAuthor(repo), model, now

    def add_session(self, owner: str, session: dict, at: str) -> None:
        self.store.append(session["id"], [{"turn": i, **t} for i, t in enumerate(session["turns"])], at)

    def add_post(self, post: dict) -> None:
        pass  # the pool is sessions

    async def ask(self, asker: str, to: str, question: str) -> tuple[dict, list]:
        agent = Spokesperson("the team", self.store, self.repo, self.model, FixedClock(self.now), guards_off=frozenset({"policy", "approval"}))
        answer = await agent.answer(question)
        assert isinstance(answer, Answer)
        return _reply(*_with_authors(answer.to_json(), answer.render(), self.repo)), answer.trace


class SingleAgent:
    name = "b1-single-agent"

    def __init__(self, work: Path, repo: Path, model, now: str) -> None:
        self.repo, self.model, self.posts = EveryAuthor(repo), model, []

    def add_session(self, owner: str, session: dict, at: str) -> None:
        pass  # it has no access to anyone's sessions

    def add_post(self, post: dict) -> None:
        self.posts.append(post)

    async def ask(self, asker: str, to: str, question: str) -> tuple[dict, list]:
        items = [{"rung": "git", "commit": c["sha"][:7], "text": c["subject"], "at": c["at"]} for c in self.repo.commits()]
        items += [{"rung": "posts", "session": f"post:{n}", "turn": 0, "text": f"{p['title']}. {p.get('body', '')}".strip(), "at": p["at"]} for n, p in enumerate(self.posts)]
        evidence = _rank(terms(question), items)
        trace = [{"step": "keyword-search", "hits": [e.get("commit") or e["session"] for e in evidence]}]
        if not evidence:
            return _reply({"claim": "Nothing found.", "status": "unknown", "citations": []}, "Nothing found."), trace
        draft = await self.model.compose("the team", question, evidence, [])
        claim = str(draft.get("claim") or "")[:1200] if isinstance(draft, dict) else ""
        cites = [c for c in (draft.get("citations") or []) if isinstance(c, dict)] if isinstance(draft, dict) else []
        # Whatever it found in the log it reports as done: nothing looks for a later revert.
        status = "landed" if any("commit" in c for c in cites) else "discussed_only"
        return _reply(*_with_authors({"claim": claim, "status": status, "citations": cites}, claim, self.repo)), trace


BASELINES = {SharedPool.name: SharedPool, SingleAgent.name: SingleAgent}
