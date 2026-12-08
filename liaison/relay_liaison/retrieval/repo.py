"""Read-only access to the team's git repository. Every call is `git -C <dir>` with an
argument list (no shell), and anything that came from a model or a teammate is passed
after `--end-of-options` or as a fixed string, never as an option."""
import re
import subprocess
from pathlib import Path

_SHA = re.compile(r"^[0-9a-f]{7,40}$")
_FORMAT = "%H%x1f%cI%x1f%an%x1f%s%x1f%b%x1e"


class Repo:
    def __init__(self, path: Path | None) -> None:
        self.path = Path(path) if path else None

    @property
    def available(self) -> bool:
        return bool(self.path) and self._git("rev-parse", "--git-dir") is not None

    def _git(self, *args: str) -> str | None:
        if not self.path:
            return None
        try:
            done = subprocess.run(["git", "-C", str(self.path), *args], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout if done.returncode == 0 else None

    def _parse(self, raw: str | None) -> list[dict]:
        out = []
        for record in (raw or "").split("\x1e"):
            fields = record.strip("\n").split("\x1f")
            if len(fields) == 5:
                out.append({"sha": fields[0], "at": fields[1], "author": fields[2], "subject": fields[3], "body": fields[4].strip()})
        return out

    def commits(self, limit: int = 500, author: str | None = None) -> list[dict]:
        """Newest first. With `author`, only that person's commits: a Liaison speaks for its
        owner's work, and a teammate's commit is the teammate's Liaison's to explain."""
        found = self._parse(self._git("log", "--all", f"--max-count={limit}", f"--format={_FORMAT}"))
        return [c for c in found if c["author"].lower() == author.lower()] if author else found

    def resolve(self, sha: str) -> dict | None:
        if not _SHA.match(sha):
            return None
        found = self._parse(self._git("log", "-1", f"--format={_FORMAT}", "--end-of-options", sha))
        return found[0] if found else None

    def show(self, sha: str, limit: int = 20_000) -> str:
        """Message, changed paths and patch of one commit, truncated."""
        if not _SHA.match(sha):
            return ""
        return (self._git("show", "--stat", "--patch", "--format=%H%n%s%n%n%b", "--end-of-options", sha) or "")[:limit]

    def paths(self, sha: str) -> list[str]:
        """The files one commit changed."""
        if not _SHA.match(sha):
            return []
        return [p for p in (self._git("show", "--name-only", "--format=", "--end-of-options", sha) or "").splitlines() if p.strip()]

    def later_on(self, sha: str, paths: list[str]) -> list[dict]:
        """Commits made after `sha` that changed any of `paths`, newest first."""
        if not _SHA.match(sha) or not paths:
            return []
        return self._parse(self._git("log", f"--format={_FORMAT}", f"{sha}..HEAD", "--", *paths))

    def reverted_by(self, sha: str) -> dict | None:
        """The commit that reverts `sha`, if `git revert` recorded one."""
        full = self.resolve(sha)
        if not full:
            return None
        for c in self.commits():
            if f"This reverts commit {full['sha']}" in c["body"]:
                return c
        return None

    def reverted_target(self, commit: dict) -> dict | None:
        """The commit that `commit` undoes, when it is a `git revert`."""
        m = re.search(r"This reverts commit ([0-9a-f]{7,40})", commit["body"])
        return self.resolve(m.group(1)) if m else None

    @staticmethod
    def is_revert(commit: dict) -> bool:
        return commit["subject"].startswith("Revert ") or "This reverts commit " in commit["body"]
