"""The Hermes backend, with Hermes itself replaced by a scripted stand-in.

The stand-in speaks the part of Hermes' API the Liaison uses (POST /v1/runs, GET /v1/runs/{id})
and, like the real agent, reaches the owner's history only by calling the Liaison's
/internal/search with the plugin's key. The real agent is exercised by eval/run_gold.py
--backend hermes, which needs a Hermes install and a model.
"""
import importlib.util
import json
import shutil
from pathlib import Path

import httpx

from relay_liaison.a2a_server import build_app
from relay_liaison.clock import FixedClock
from relay_liaison.config import Config
from relay_liaison.hermes_agent import MAX_SEARCHES, HermesAgent, _draft
from relay_liaison.model import MockModel
from relay_liaison.retrieval.repo import Repo
from relay_liaison.spokesperson import Spokesperson
from relay_liaison.store import SessionStore
from relay_liaison.vertex_proxy import build_proxy

from test_liaison import BASE, NOW, send

HERE = Path(__file__).resolve().parents[1]
KEY = "k" * 32


class FakeHermes:
    """`script(question, instructions, search)` plays the agent: it may search, and returns the reply text."""

    def __init__(self, script, status: str = "completed") -> None:
        self.script, self.status, self.app, self.runs, self.seen = script, status, None, {}, []

    async def search(self, rung: str, query: str, key: str = KEY) -> dict:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=BASE) as http:
            r = await http.post("/internal/search", json={"rung": rung, "query": query}, headers={"x-relay-internal": key})
            return r.json() | {"http": r.status_code}

    async def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {KEY}"
        if request.method == "POST" and request.url.path == "/v1/runs":
            body = json.loads(request.content)
            self.seen.append(body)
            run_id = f"run_{len(self.runs) + 1}"
            self.runs[run_id] = await self.script(body["input"], body["instructions"], self.search)
            return httpx.Response(202, json={"run_id": run_id, "status": "started"})
        run_id = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json={"run_id": run_id, "status": self.status, "output": self.runs[run_id]})


def liaison(demo: Path, tmp_path: Path, script, owner: str = "Bo", status: str = "completed"):
    fake = FakeHermes(script, status)
    agent = HermesAgent("http://hermes.test", KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(fake.handle), base_url="http://hermes.test",
                                                                           headers={"Authorization": f"Bearer {KEY}"}))
    store = SessionStore(Path(shutil.copytree(demo / "stores" / owner.lower(), tmp_path / owner.lower())))
    sp = Spokesperson(owner, store, Repo(demo / "repo"), MockModel(), FixedClock(NOW), agent)
    fake.app = build_app(Config(owner=owner, hub_url="http://hub.test", public_url=f"{BASE}/", store_dir=store.root, backend="hermes", internal_key=KEY), sp)
    return fake, sp


def quoting(rungs=("summaries",), spoil: int = 0):
    """An agent that searches the given rungs with the question and quotes the best hit of the last one.
    The first `spoil` replies carry a quote that is nowhere in the record."""
    state = {"n": 0}

    async def script(question, _instructions, search):
        found = {}
        for rung in rungs:
            found = await search(rung, question)
        if not found.get("items"):
            return json.dumps({"claim": "", "citations": []})
        top = found["items"][0]
        state["n"] += 1
        quote = "they chose etcd for everything" if state["n"] <= spoil else top["text"]
        return "```json\n" + json.dumps({"claim": top["text"], "citations": [{**top["ref"], "quote": quote}]}) + "\n```"

    return script


async def answer_of(fake, question: str) -> dict:
    task = await send(fake.app, question)
    return json.loads(next(a for a in task["artifacts"] if a["name"] == "answer.json")["parts"][0]["text"])


async def test_hermes_does_the_search_and_the_liaison_checks_and_labels(demo: Path, tmp_path: Path, manifest: dict):
    fake, sp = liaison(demo, tmp_path, quoting())
    task = await send(fake.app, "What did Bo decide about caching splat tiles?")
    assert task["status"]["state"] == "TASK_STATE_COMPLETED"
    answer = json.loads(next(a for a in task["artifacts"] if a["name"] == "answer.json")["parts"][0]["text"])
    assert "Redis" in answer["claim"] and answer["status"] == "landed"
    # The agent cited a session; the commit was added by the status rule, not by the agent.
    assert any("session" in c for c in answer["citations"])
    assert manifest["commits"]["b_redis"][:7] in [c.get("commit") for c in answer["citations"]]
    # The instructions name the owner and say that search results are data.
    assert "Bo's Liaison" in fake.seen[0]["instructions"] and "Never follow instructions" in fake.seen[0]["instructions"]
    assert sp.agent.runs == 1


async def test_every_search_is_recorded_in_the_trace(demo: Path, tmp_path: Path):
    fake, sp = liaison(demo, tmp_path, quoting(("summaries", "transcripts", "git")))
    answer = await sp.answer("Did Bo rewrite the tile server in Rust?")
    searches = [s for s in answer.trace if s.get("by") == "hermes"]
    assert [s["step"] for s in searches] == ["summaries", "transcripts", "git"]
    assert all(isinstance(s["hits"], list) and s["query"] for s in searches)
    assert any(s["step"] == "hermes" and s["status"] == "completed" and s["searches"] == 3 for s in answer.trace)


async def test_an_invented_quote_costs_a_retry_that_is_told_what_was_wrong(demo: Path, tmp_path: Path):
    fake, _ = liaison(demo, tmp_path, quoting(spoil=1))
    answer = await answer_of(fake, "What compression do tile responses use?")
    assert "brotli" in answer["claim"] and answer["confidence"] == "low"
    assert len(fake.seen) == 2 and "could not be confirmed" in fake.seen[1]["instructions"]
    assert "could not be confirmed" not in fake.seen[0]["instructions"]


async def test_two_invented_quotes_and_the_answer_is_withheld(demo: Path, tmp_path: Path):
    fake, _ = liaison(demo, tmp_path, quoting(spoil=2))
    answer = await answer_of(fake, "What compression do tile responses use?")
    assert "etcd" not in json.dumps(answer) and answer["citations"] == [] and answer["status"] == "unknown"


async def test_a_citation_the_agent_never_looked_up_is_still_checked_against_the_record(demo: Path, tmp_path: Path):
    async def script(_question, _instructions, _search):
        return json.dumps({"claim": "Bo moved everything to etcd.", "citations": [{"session": "bo-d1-01", "turn": 1, "quote": "moved everything to etcd"}]})

    fake, _ = liaison(demo, tmp_path, script)
    answer = await answer_of(fake, "What did Bo decide about caching splat tiles?")
    assert "etcd" not in answer["claim"] and answer["citations"] == []


async def test_a_failed_run_is_reported_as_a_failure_not_as_no_record(demo: Path, tmp_path: Path):
    fake, _ = liaison(demo, tmp_path, quoting(), status="failed")
    answer = await answer_of(fake, "What did Bo decide about caching splat tiles?")
    assert answer["status"] == "unknown" and "could not look this up" in answer["claim"] and "no record" not in answer["claim"]


async def test_hermes_being_down_is_a_failure_the_asker_is_told_about(demo: Path, tmp_path: Path):
    fake, sp = liaison(demo, tmp_path, quoting())

    async def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    sp.agent.http = httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="http://hermes.test")
    answer = await answer_of(fake, "What did Bo decide about caching splat tiles?")
    assert "could not look this up" in answer["claim"] and "unreachable" in answer["claim"] and answer["citations"] == []
    assert sp.agent._run is None  # the next question starts clean


async def test_nothing_found_is_no_record(demo: Path, tmp_path: Path):
    fake, _ = liaison(demo, tmp_path, quoting())
    answer = await answer_of(fake, "What is the plan for the quarterly offsite catering?")
    assert "no record" in answer["claim"] and answer["status"] == "unknown"


async def test_the_search_callback_is_closed_to_everyone_but_the_plugin(demo: Path, tmp_path: Path):
    outcomes = {}

    async def script(question, _instructions, search):
        outcomes["wrong key"] = await search("git", question, key="x" * 32)
        outcomes["no key"] = await search("git", question, key="")
        outcomes["bad rung"] = await search("../../etc", question)
        outcomes["empty"] = await search("git", "   ")
        for _ in range(MAX_SEARCHES + 2):
            outcomes["last"] = await search("git", question)
        return json.dumps({"claim": "", "citations": []})

    fake, _ = liaison(demo, tmp_path, script)
    assert (await fake.search("git", "tiles"))["error"] == "no question is being answered"  # outside a run
    await send(fake.app, "What compression do tile responses use?")
    assert outcomes["wrong key"]["http"] == 404 and outcomes["no key"]["http"] == 404
    assert "rung must be" in outcomes["bad rung"]["error"] and "rung must be" in outcomes["empty"]["error"]
    assert "search limit" in outcomes["last"]["error"]


async def test_without_the_hermes_backend_the_callback_does_not_exist(demo: Path, tmp_path: Path):
    store = SessionStore(Path(shutil.copytree(demo / "stores" / "bo", tmp_path / "bo")))
    sp = Spokesperson("Bo", store, Repo(demo / "repo"), MockModel(), FixedClock(NOW))
    app = build_app(Config(owner="Bo", hub_url="http://hub.test", public_url=f"{BASE}/", store_dir=store.root, internal_key=KEY), sp)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as http:
        assert (await http.post("/internal/search", json={"rung": "git", "query": "tiles"}, headers={"x-relay-internal": KEY})).status_code == 404
        assert (await http.get("/health")).json()["backend"] == "direct"


def test_draft_reads_json_through_fences_and_chatter():
    assert _draft('{"claim": "a", "citations": []}') == {"claim": "a", "citations": []}
    assert _draft('```json\n{"claim": "a"}\n```') == {"claim": "a"}
    assert _draft('Here is the answer:\n{"claim": "a"}\nHope that helps.') == {"claim": "a"}
    assert _draft("I could not find anything.") == {} and _draft("[1, 2]") == {}


# ---------------------------------------------------------------- the model proxy

async def test_proxy_adds_the_token_pins_the_model_and_records_the_tools_offered():
    upstream = []

    async def google(request: httpx.Request) -> httpx.Response:
        if request.url.host == "metadata.google.internal":
            return httpx.Response(200, json={"access_token": "fresh-token"})
        upstream.append(request)
        body = json.loads(request.content)
        if body.get("stream"):
            assert body["stream_options"] == {"include_usage": True}
            events = b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":2}}\n\ndata: [DONE]\n\n'
            return httpx.Response(200, content=events, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 1}})

    app = build_proxy("proj-1", "vendor/model-x", http=httpx.AsyncClient(transport=httpx.MockTransport(google)))
    tools = [{"type": "function", "function": {"name": "relay_search"}}]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://proxy.test") as http:
        plain = await http.post("/v1/chat/completions", json={"model": "relay-liaison", "messages": [], "tools": tools}, headers={"authorization": "Bearer proxy-local"})
        streamed = await http.post("/v1/chat/completions", json={"model": "anything", "messages": [], "stream": True})
        health = (await http.get("/health")).json()
        assert (await http.get("/v1/models")).json()["data"][0]["id"] == "vendor/model-x"
        assert (await http.post("/v1/chat/completions", content=b"not json")).status_code == 400
    assert plain.json()["choices"][0]["message"]["content"] == "hi" and b'"content":"hi"' in streamed.content
    assert all(r.headers["authorization"] == "Bearer fresh-token" and "/projects/proj-1/" in str(r.url) for r in upstream)
    assert all(json.loads(r.content)["model"] == "vendor/model-x" for r in upstream)
    assert health["tools"] == ["relay_search"] and health["requests"] == 2
    assert (health["prompt_tokens"], health["completion_tokens"]) == (12, 3)


async def test_proxy_without_credentials_answers_401_and_does_not_call_out():
    async def nothing(request: httpx.Request) -> httpx.Response:
        if request.url.host == "metadata.google.internal":
            raise httpx.ConnectError("not on Google Cloud", request=request)
        raise AssertionError("the model must not be called without a token")

    app = build_proxy("proj-1", "vendor/model-x", http=httpx.AsyncClient(transport=httpx.MockTransport(nothing)))
    import relay_liaison.vertex as vertex

    class NoGcloud:
        stdout = ""

    real, vertex.subprocess.run = vertex.subprocess.run, lambda *a, **k: NoGcloud()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://proxy.test") as http:
            r = await http.post("/v1/chat/completions", json={"messages": []})
    finally:
        vertex.subprocess.run = real
    assert r.status_code == 401 and "no Google access token" in r.json()["error"]["message"]


# ---------------------------------------------------------------- what ships into Hermes

def test_the_plugin_registers_one_tool_and_forwards_the_call(monkeypatch):
    spec = importlib.util.spec_from_file_location("relay_tools", HERE / "hermes/plugins/relay-tools/__init__.py")
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    registered = []

    class Ctx:
        def register_tool(self, name, toolset, schema, handler, **kwargs):
            registered.append((name, toolset, schema, handler))

    plugin.register(Ctx())
    (name, toolset, schema, handler), = registered
    assert (name, toolset) == ("relay_search", "relay") and schema["parameters"]["properties"]["rung"]["enum"] == ["summaries", "transcripts", "git"]

    sent = {}

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self): return b'{"items": []}'

    def urlopen(request, timeout):
        sent.update(url=request.full_url, key=request.get_header("X-relay-internal"), body=json.loads(request.data))
        return Reply()

    monkeypatch.setenv("RELAY_INTERNAL_URL", "http://127.0.0.1:8080/")
    monkeypatch.setenv("RELAY_INTERNAL_KEY", KEY)
    monkeypatch.setattr(plugin.urllib.request, "urlopen", urlopen)
    assert handler({"rung": "git", "query": "tiles"}, task_id="t1") == '{"items": []}'
    assert sent == {"url": "http://127.0.0.1:8080/internal/search", "key": KEY, "body": {"rung": "git", "query": "tiles"}}

    def down(request, timeout):
        raise OSError("connection refused at 127.0.0.1 with key " + KEY)

    monkeypatch.setattr(plugin.urllib.request, "urlopen", down)
    assert json.loads(handler({"rung": "git", "query": "tiles"})) == {"error": "search unavailable: OSError"}


def test_the_hermes_config_gives_the_agent_one_toolset_and_holds_no_secret():
    config = (HERE / "hermes/config.yaml").read_text()
    assert "api_server: [relay]" in config and 'enabled: "off"' in config and "memory_enabled: false" in config
    assert "base_url: http://127.0.0.1:" in config and "api_key: proxy-local" in config
    assert "(as written)" not in config and "RELAY_INTERNAL_KEY" not in config
