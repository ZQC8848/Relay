"""What a Liaison says it can answer: the skills of its Agent Card.

The Researcher picks whom to ask by reading cards, so a card has to say more than "ask me".
Each area the owner has committed to becomes a skill, tagged with the words of those commit
subjects; one more skill carries the words of what was only talked about. Everything here
is computed from the owner's own history by counting. A card is visible to the workspace,
so it carries topic words only: no sentences, no quotes, no file contents.
"""
import re
from collections import Counter

from ..retrieval.repo import Repo
from ..store import SessionStore
from ..text import terms

MAX_TAGS = 12


def _top(counter: Counter) -> list[str]:
    return [word for word, _ in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_TAGS]]


def skills(owner: str, store: SessionStore, repo: Repo) -> list[dict]:
    areas: dict[str, Counter] = {}
    latest: dict[str, str] = {}
    counts: Counter = Counter()
    for commit in repo.commits(author=owner):
        if Repo.is_revert(commit):
            continue
        for area in {path.split("/")[0] if "/" in path else "root" for path in repo.paths(commit["sha"])}:
            area = re.sub(r"[^a-z0-9_-]", "-", area.lower())[:40] or "root"
            areas.setdefault(area, Counter()).update(terms(commit["subject"]))
            latest[area] = max(latest.get(area, ""), commit["at"][:10])
            counts[area] += 1
    out = [{"id": "ask", "name": f"Ask about {owner}'s work", "description": f"Question answering over {owner}'s sessions and commits.", "tags": ["qa"]}]
    for area in sorted(areas):
        out.append({"id": area, "name": area, "description": f"{counts[area]} commit(s) by {owner}, latest {latest[area]}", "tags": _top(areas[area])})
    talked: Counter = Counter()
    for turn in store.all_turns():
        talked.update(terms(turn["text"], drop={owner.lower()}))
    if talked:
        out.append({"id": "discussed", "name": "discussed in sessions", "description": f"Topics in {owner}'s sessions, landed or not.", "tags": _top(talked)})
    return out[:20]
