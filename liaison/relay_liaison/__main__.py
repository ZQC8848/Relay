"""python -m relay_liaison"""
import asyncio

import httpx
import uvicorn

from .a2a_server import build_app
from .clock import HubClock
from .config import Config
from .model import make_model
from .retrieval.repo import Repo
from .spokesperson import Spokesperson
from .state.snapshot import Snapshot, backend_for
from .store import SessionStore


def main() -> None:
    config = Config.from_env()
    clock = HubClock(config.hub_url, httpx.AsyncClient())
    agent = None
    if config.backend == "hermes":
        from .hermes_agent import HermesAgent

        if len(config.hermes_key) < 16 or len(config.internal_key) < 16:
            raise SystemExit("LIAISON_BACKEND=hermes needs API_SERVER_KEY and RELAY_INTERNAL_KEY, 16 characters or more each")
        agent = HermesAgent(config.hermes_url, config.hermes_key)
    # Memory first: whatever an earlier container knew is put back before anything is served.
    snapshot = None
    backend = backend_for(config.snapshot, config.owner)
    if backend:
        snapshot = Snapshot(config.store_dir, backend)
        restored = asyncio.run(snapshot.restore())
        print(f"liaison: restored {restored} file(s) from {snapshot.where}", flush=True)
    repo_dir = config.repo_dir
    if not repo_dir and config.repo_bundle:
        from .state.repo_bundle import fetch

        repo_dir = fetch(config.repo_bundle, config.store_dir.parent / "repo")
        print(f"liaison: team repository {'cloned from' if repo_dir else 'not found at'} {config.repo_bundle}", flush=True)
    model = make_model(config.model, label="label" not in config.guards_off)
    if config.guards_off:
        print(f"liaison: GUARDRAILS OFF for this run: {', '.join(sorted(config.guards_off))}", flush=True)
    spokesperson = Spokesperson(config.owner, SessionStore(config.store_dir), Repo(repo_dir), model, clock, agent, config.policy, config.guards_off)
    researcher = None
    if config.token and config.workspace:
        from .research.hub import HubClient
        from .researcher import Researcher

        researcher = Researcher(config.owner, HubClient(config.hub_url, config.workspace, config.token), spokesperson.repo, model, spokesperson, "reply-screen" not in config.guards_off)
    uvicorn.run(build_app(config, spokesperson, researcher, snapshot), host="0.0.0.0", port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
