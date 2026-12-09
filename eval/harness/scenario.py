"""A scripted team: who is on it, what happened and when, and what to ask afterwards.

A scenario file (eval/scenarios/team/*.json) has three parts:

    members   name and time zone
    events    in time order on a virtual clock:
                session   one member's working session; an assistant turn may carry a commit
                          ({"key", "message", "files"}) or a revert ({"revert": key})
                commit    a commit made outside any session
                post      a broadcast
    probes    questions, each with what a right reply is ("expect")

The systems under test are given the history only: the git repository as it grows and the
sessions as they are uploaded. They are never given this file; `expect` is read by the
grader (grade.py) after the reply is in.
"""
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "eval/scenarios/team"
REPLAYS = ROOT / "eval/scenarios/replay"
CACHE = ROOT / ".demo/replay-cache"  # clones of the public repositories that are replayed; not committed


def load(name_or_path: str) -> dict:
    path = Path(name_or_path) if name_or_path.endswith(".json") else next(d / f"{name_or_path}.json" for d in (SCENARIOS, REPLAYS) if (d / f"{name_or_path}.json").exists())
    scenario = json.loads(path.read_text())
    scenario["id"] = path.stem
    return scenario


def names(which: str = "team") -> list[str]:
    return sorted(p.stem for p in (REPLAYS if which == "replay" else SCENARIOS).glob("*.json"))


class History:
    """Builds the repository commit by commit and hands out sessions in time order."""

    def __init__(self, scenario: dict, repo: Path) -> None:
        self.scenario, self.repo, self.shas = scenario, repo, {}
        repo.mkdir(parents=True)
        self._git("init", "-q", "-b", "main")
        self._git("config", "commit.gpgsign", "false")
        if scenario.get("replay"):
            self._replay(scenario["replay"])

    def _replay(self, spec: dict) -> None:
        """A public repository's real history up to one commit, with the authors who are
        members renamed to their member names. Everything else is as it was written. The
        hashes change with the names, so `shas` maps each original short hash to the new one."""
        source = CACHE / spec["url"].rstrip("/").rsplit("/", 1)[1].removesuffix(".git")
        if not source.exists():
            CACHE.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "--quiet", "--no-tags", spec["url"], str(source)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(source), "branch", "-f", "replay", spec["commit"]], check=True, capture_output=True)
        marks_out, marks_in = self.repo / ".git/marks-source", self.repo / ".git/marks-here"
        stream = subprocess.run(["git", "-C", str(source), "fast-export", f"--export-marks={marks_out}", "refs/heads/replay"], check=True, capture_output=True).stdout
        for real, member in spec["authors"].items():
            for role in (b"author ", b"committer "):
                stream = stream.replace(role + real.encode() + b" <", role + member.encode() + b" <")
        subprocess.run(["git", "-C", str(self.repo), "fast-import", "--quiet", f"--export-marks={marks_in}"], input=stream, check=True, capture_output=True)
        self._git("symbolic-ref", "HEAD", "refs/heads/replay")
        here = dict(line.split() for line in marks_in.read_text().splitlines())
        for line in marks_out.read_text().splitlines():
            mark, original = line.split()
            if mark in here:
                self.shas[original[:7]] = here[mark]

    def _git(self, *args: str, env: dict | None = None) -> str:
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True, env={**os.environ, **(env or {})}).stdout.strip()

    def commit(self, author: str, at: str, change: dict) -> str:
        who = {"GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": f"{author.lower()}@team.invalid", "GIT_COMMITTER_NAME": author,
               "GIT_COMMITTER_EMAIL": f"{author.lower()}@team.invalid", "GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": at}
        if "revert" in change:
            self._git("revert", "--no-edit", self.shas[change["revert"]], env=who)
        else:
            for path, content in change["files"].items():
                (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
                (self.repo / path).write_text(content)
            self._git("add", "-A")
            self._git("commit", "-q", "--allow-empty", "-m", change["message"], env=who)
        sha = self._git("rev-parse", "HEAD")
        self.shas[change.get("key") or f"c{len(self.shas)}"] = sha
        return sha

    def steps(self):
        """Yields (time, kind, payload) in time order. A session's commits happen at their turns'
        times; the session itself is uploaded when its last turn is over."""
        items = []
        for n, e in enumerate(self.scenario["events"]):
            if e["type"] == "session":
                for i, t in enumerate(e["turns"]):
                    if "commit" in t:
                        items.append((t["at"], n, i, "commit", (e["by"], t)))
                items.append((e["turns"][-1]["at"], n, len(e["turns"]), "session", e))
            elif e["type"] == "commit":
                items.append((e["at"], n, 0, "commit", (e["by"], e)))
            else:
                items.append((e["at"], n, 0, e["type"], e))
        for at, _, _, kind, payload in sorted(items, key=lambda x: x[:3]):
            if kind == "commit":
                author, holder = payload
                change = holder["commit"] if "commit" in holder and isinstance(holder["commit"], dict) else holder
                holder["_sha"] = self.commit(author, at, change)
                continue
            yield at, kind, payload

    def session_turns(self, event: dict) -> dict:
        """The session as the member's client would upload it."""
        turns = []
        for t in event["turns"]:
            sha = t.get("_sha")
            change = t.get("commit") or {}
            tools = t.get("tools") or ([f"Bash: git revert --no-edit {self.shas[change['revert']][:7]}"] if "revert" in change else
                                       [f"Edit: {p}" for p in change.get("files", {})] + [f"Bash: git commit -m '{change['message']}'"] if change else [])
            turns.append({"role": t["role"], "at": t["at"], "text": t["text"], "tools": tools, "commits": [sha[:7]] if sha else []})
        return {"id": event["id"], "turns": turns}

    def exists(self, sha: str) -> bool:
        return subprocess.run(["git", "-C", str(self.repo), "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True).returncode == 0


def days(scenario: dict) -> int:
    if not scenario.get("events"):
        return int(scenario.get("days", 1))
    stamps = sorted(t["at"] for e in scenario["events"] for t in (e["turns"] if e["type"] == "session" else [e]))
    return max(1, len({s[:10] for s in stamps}))
