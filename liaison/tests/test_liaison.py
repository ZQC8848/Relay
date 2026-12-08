"""The Liaison skeleton, driven only through A2A with the SDK client."""
import uuid
from pathlib import Path

import httpx
import pytest
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.types import Message, Part, Role, SendMessageRequest, TaskState

from relay_liaison.a2a_server import build_app
from relay_liaison.clock import FixedClock
from relay_liaison.config import Config
from relay_liaison.model import MockModel, make_model
from relay_liaison.spokesperson import Spokesperson

NOW = "2026-12-08T18:00:00.000Z"
BASE = "http://liaison.test"


@pytest.fixture
def notes(tmp_path: Path) -> Path:
    (tmp_path / "caching.md").write_text(
        "# Caching\nBo decided to cache splat tiles in Redis with a 15 minute TTL.\nMemcached was rejected.\n"
    )
    (tmp_path / "auth.md").write_text("# Auth\nTokens rotate every 24 hours.\n")
    return tmp_path


async def ask(notes: Path, question: str):
    config = Config(owner="Bo", hub_url="http://hub.test", public_url=f"{BASE}/", notes_dir=notes)
    app = build_app(config, Spokesperson("Bo", notes, MockModel(), FixedClock(NOW)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as http:
        card = await A2ACardResolver(http, BASE).get_agent_card()
        client = await create_client(card, client_config=ClientConfig(streaming=False, httpx_client=http))
        request = SendMessageRequest(
            message=Message(message_id=str(uuid.uuid4()), role=Role.ROLE_USER, parts=[Part(text=question)])
        )
        task = None
        async for event in client.send_message(request):
            if event.WhichOneof("payload") == "task":
                task = event.task
        return card, task


async def test_answer_is_grounded_cited_and_dated(notes):
    card, task = await ask(notes, "What did Bo decide about caching in Redis?")
    assert card.name == "Bo's Liaison"
    assert card.supported_interfaces[0].url == f"{BASE}/"
    assert task.status.state == TaskState.TASK_STATE_COMPLETED
    text = task.artifacts[0].parts[0].text
    assert "Redis with a 15 minute TTL" in text
    assert "caching.md:2" in text
    assert f"as of {NOW}" in text
    assert "Tokens rotate" not in text


async def test_same_question_same_answer(notes):
    first = (await ask(notes, "How often do tokens rotate?"))[1].artifacts[0].parts[0].text
    second = (await ask(notes, "How often do tokens rotate?"))[1].artifacts[0].parts[0].text
    assert first == second and "auth.md:2" in first


async def test_no_evidence_is_said_plainly(notes):
    _, task = await ask(notes, "Which database vendor hosts billing?")
    text = task.artifacts[0].parts[0].text
    assert text.startswith("I have no record of Bo working on that.")
    assert "sources" not in text


def test_only_the_mock_model_exists_so_far():
    assert make_model("mock").name == "mock"
    with pytest.raises(ValueError):
        make_model("deepseek")
