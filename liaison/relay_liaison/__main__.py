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
    spokesperson = Spokesperson(config.owner, SessionStore(config.store_dir), Repo(config.repo_dir), make_model(config.model), clock)
    uvicorn.run(build_app(config, spokesperson), host="0.0.0.0", port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
