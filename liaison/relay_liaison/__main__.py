"""python -m relay_liaison"""
import httpx
import uvicorn

from .a2a_server import build_app
from .clock import HubClock
from .config import Config
from .model import make_model
from .spokesperson import Spokesperson


def main() -> None:
    config = Config.from_env()
    clock = HubClock(config.hub_url, httpx.AsyncClient())
    spokesperson = Spokesperson(config.owner, config.notes_dir, make_model(config.model), clock)
    uvicorn.run(build_app(config, spokesperson), host="0.0.0.0", port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
