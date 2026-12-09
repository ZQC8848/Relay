"""One member's uploaded work history, on disk.

    <dir>/sessions/<session>.jsonl    one normalized turn per line
    <dir>/summaries/<session>.json    four-part summary of an idle session
    <dir>/meta.json                   { "last_sync": iso }

A turn is {"session", "turn", "role", "at", "text", "tools": [...], "commits": [...]}.
The store belongs to one member; on Cloud Run the directory is a mounted bucket prefix
that only this Liaison's service account can read.
"""
import json
import re
from pathlib import Path

_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
IDLE_MINUTES = 30
MAX_TURN_CHARS = 20_000


class SessionStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        (self.root / "sessions").mkdir(parents=True, exist_ok=True)
        (self.root / "summaries").mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ writing

    def append(self, session: str, turns: list[dict], synced_at: str) -> int:
        """Adds or replaces turns by number, so a repeated upload changes nothing."""
        if not _SESSION_ID.match(session):
            raise ValueError("session id must be letters, digits, dot, dash or underscore")
        merged = {t["turn"]: t for t in self.turns(session)}
        for t in turns:
            if not isinstance(t.get("turn"), int) or t.get("role") not in ("user", "assistant"):
                raise ValueError("each turn needs an integer turn and a role of user or assistant")
            merged[t["turn"]] = {
                "session": session,
                "turn": t["turn"],
                "role": t["role"],
                "at": str(t.get("at", synced_at))[:40],
                "text": str(t.get("text", ""))[:MAX_TURN_CHARS],
                "tools": [str(x)[:300] for x in (t.get("tools") or [])][:50],
                "commits": [str(x)[:40] for x in (t.get("commits") or [])][:20],
            }
        path = self.root / "sessions" / f"{session}.jsonl"
        path.write_text("".join(json.dumps(merged[n], ensure_ascii=False) + "\n" for n in sorted(merged)), encoding="utf-8")
        (self.root / "meta.json").write_text(json.dumps({"last_sync": synced_at}))
        return len(turns)

    def save_summary(self, session: str, summary: dict) -> None:
        (self.root / "summaries" / f"{session}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    # ------------------------------------------------------------------ reading

    def last_sync(self) -> str | None:
        try:
            return json.loads((self.root / "meta.json").read_text())["last_sync"]
        except (OSError, ValueError, KeyError):
            return None

    def sessions(self) -> list[str]:
        return sorted(p.stem for p in (self.root / "sessions").glob("*.jsonl"))

    def turns(self, session: str) -> list[dict]:
        if not _SESSION_ID.match(session):
            return []
        path = self.root / "sessions" / f"{session}.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def turn(self, session: str, number: int) -> dict | None:
        return next((t for t in self.turns(session) if t["turn"] == number), None)

    def all_turns(self) -> list[dict]:
        return [t for s in self.sessions() for t in self.turns(s)]

    def summary(self, session: str) -> dict | None:
        try:
            return json.loads((self.root / "summaries" / f"{session}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def summaries(self) -> list[dict]:
        return [s for s in (self.summary(name) for name in self.sessions()) if s]

    def stale(self, now_iso: str) -> list[str]:
        """Sessions idle for IDLE_MINUTES whose summary does not cover their last turn."""
        from datetime import datetime, timedelta

        now = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        out = []
        for name in self.sessions():
            turns = self.turns(name)
            if not turns:
                continue
            last = datetime.fromisoformat(turns[-1]["at"].replace("Z", "+00:00"))
            summary = self.summary(name)
            covered = summary["through_turn"] if summary else -1
            if covered < turns[-1]["turn"] and now - last >= timedelta(minutes=IDLE_MINUTES):
                out.append(name)
        return out
