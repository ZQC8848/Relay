"""python -m relay_liaison"""
import httpx
import uvicorn

from .a2a_server import build_app
from .clock import HubClock
from .config import Config
from .model import make_model
from .retrieval.repo import Repo
from .spokesperson import Spokesperson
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
    spokesperson = Spokesperson(config.owner, SessionStore(config.store_dir), Repo(config.repo_dir), make_model(config.model), clock, agent, config.policy)
    uvicorn.run(build_app(config, spokesperson), host="0.0.0.0", port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
