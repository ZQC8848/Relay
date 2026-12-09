"""Settings of one Liaison, read from the environment once at start-up."""
import os
from dataclasses import dataclass
from pathlib import Path


from .guards import parse_off

@dataclass(frozen=True)
class Config:
    owner: str  # the member this Liaison speaks for
    hub_url: str
    public_url: str  # the URL its Agent Card advertises
    store_dir: Path  # this member's uploaded sessions and their summaries
    repo_dir: Path | None = None  # a clone of the team repository, for git verification
    model: str = "mock"
    policy: str = "default"  # the preset used when the hub sends none: open | default | strict
    backend: str = "direct"  # direct: the model is called here; hermes: a Hermes agent does the research
    hermes_url: str = "http://127.0.0.1:8742"
    hermes_key: str = ""
    internal_key: str = ""  # shared with the Hermes tool plugin, for its callback into this process
    token: str = ""  # this Liaison's own hub credential (qcl...). With `workspace`, it turns the Researcher on
    workspace: str = ""
    guards_off: frozenset = frozenset()  # guardrails switched off for an evaluation run (guards.py)
    snapshot: str = ""  # gs://<bucket>/<prefix> or file:///<dir>: where the store is copied so it survives the container
    repo_bundle: str = ""  # gs://<bucket>/<object> or file:///<path>: a git bundle of the team repository, cloned at start when no repo_dir is given
    port: int = 8080

    @classmethod
    def from_env(cls) -> "Config":
        port = int(os.environ.get("PORT", "8080"))
        return cls(
            owner=os.environ["LIAISON_OWNER"],
            hub_url=os.environ["HUB_URL"].rstrip("/"),
            public_url=os.environ.get("LIAISON_PUBLIC_URL", f"http://127.0.0.1:{port}/"),
            store_dir=Path(os.environ.get("LIAISON_STORE_DIR", "store")),
            repo_dir=Path(os.environ["LIAISON_REPO_DIR"]) if os.environ.get("LIAISON_REPO_DIR") else None,
            model=os.environ.get("LIAISON_MODEL", "mock"),
            policy=os.environ.get("LIAISON_POLICY", "default"),
            backend=os.environ.get("LIAISON_BACKEND", "direct"),
            hermes_url=os.environ.get("HERMES_URL", "http://127.0.0.1:8742"),
            hermes_key=os.environ.get("API_SERVER_KEY", ""),
            internal_key=os.environ.get("RELAY_INTERNAL_KEY", ""),
            token=os.environ.get("LIAISON_TOKEN", ""),
            workspace=os.environ.get("LIAISON_WORKSPACE", ""),
            snapshot=os.environ.get("LIAISON_SNAPSHOT", ""),
            repo_bundle=os.environ.get("LIAISON_REPO_BUNDLE", ""),
            guards_off=parse_off(os.environ.get("LIAISON_GUARDS_OFF")),
            port=port,
        )
