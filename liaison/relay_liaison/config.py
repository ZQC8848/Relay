"""Settings of one Liaison, read from the environment once at start-up."""
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    owner: str  # the member this Liaison speaks for
    hub_url: str
    public_url: str  # the URL its Agent Card advertises
    notes_dir: Path
    model: str = "mock"
    port: int = 8080

    @classmethod
    def from_env(cls) -> "Config":
        port = int(os.environ.get("PORT", "8080"))
        return cls(
            owner=os.environ["LIAISON_OWNER"],
            hub_url=os.environ["HUB_URL"].rstrip("/"),
            public_url=os.environ.get("LIAISON_PUBLIC_URL", f"http://127.0.0.1:{port}/"),
            notes_dir=Path(os.environ.get("LIAISON_NOTES_DIR", "notes")),
            model=os.environ.get("LIAISON_MODEL", "mock"),
            port=port,
        )
