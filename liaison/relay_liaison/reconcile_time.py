"""Reading ISO times from wherever they come (git, sessions, the hub) into one comparable form."""
from datetime import datetime, timezone


def when(iso: str | None) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
