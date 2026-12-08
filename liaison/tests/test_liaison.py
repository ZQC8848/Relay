"""The Spokesperson over the demo history: retrieval, citations, verification, and the A2A surface."""
import json
import shutil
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
from relay_liaison.retrieval import citations
from relay_liaison.retrieval.git_verify import abandoned
from relay_liaison.retrieval.repo import Repo
from relay_liaison.spokesperson import Answer, ApprovalNeeded, Spokesperson
from relay_liaison.store import SessionStore
from relay_liaison.text import terms

NOW = "2026-12-09T02:00:00.000Z"
BASE = "http://liaison.test"


def spokesperson(demo: Path, owner: str, model=None, tmp: Path | None = None) -> Spokesperson:
    store_dir = demo / "stores" / owner.lower()
    if tmp:  # a private copy, for tests that write
        store_dir = Path(shutil.copytree(store_dir, tmp / owner.lower()))
    return Spokesperson(owner, SessionStore(store_dir), Repo(demo / "repo"), model or MockModel(), FixedClock(NOW))


# ---------------------------------------------------------------- the ten gold questions

async def test_gold_questions_in_mock_mode(demo: Path, manifest: dict, gold: list[dict], tmp_path: Path):
    people = {name: spokesperson(demo, name, tmp=tmp_path) for name in ("Alice", "Bo", "Kai")}
    failures = []
    for q in gold:
        answer = await people[q["to"]].answer(q["question"])
        assert isinstance(answer, Answer)
        problems = []
        if answer.status != q["status"]:
            problems.append(f"status {answer.status}, expected {q['status']}")
        problems += [f"claim lacks {text!r}" for text in q["contains"] if text.lower() not in answer.claim.lower()]
        if "commit" in q and manifest["commits"][q["commit"]][:7] not in [c.get("commit") for c in answer.citations]:
            problems.append(f"commit {q['commit']} not cited")
        rung = next((step["step"] for step in answer.trace if step.get("sufficient")), None)
        if rung != q["rung"]:
            problems.append(f"stopped at {rung}, expected {q['rung']}")
        if not any("session" in c for c in answer.citations):
            problems.append("no session cited")
        if answer.as_of != manifest["last_sync"][q["to"]]:
            problems.append(f"as_of {answer.as_of}")
        if problems:
            failures.append(f"{q['id']}: {'; '.join(problems)} :: {answer.render()}")
    assert not failures, "\n".join(failures)
    assert sorted({q["status"] for q in gold}) == ["discussed_only", "landed", "reversed"]


async def test_answer_shape_and_confidence(demo: Path, tmp_path: Path):
    bo = spokesperson(demo, "Bo", tmp=tmp_path)
    answer = await bo.answer("What did Bo decide about caching splat tiles?")
    assert set(answer.to_json()) == {"claim", "status", "citations", "as_of", "confidence", "withheld"}
    assert answer.confidence == "high" and answer.withheld == []
    assert [step["step"] for step in answer.trace] == ["policy", "summaries", "citations", "verify"]
    assert (await bo.answer("Did Bo rewrite the tile server in Rust?")).confidence == "medium"
    kai = spokesperson(demo, "Kai", tmp=tmp_path)
    assert "[reversed: commit 4bac56c was reverted by 3818e29]" in (await kai.answer("Does training use SH degree 3?")).render()
    nothing = await bo.answer("What is the densification threshold?")
    assert nothing.status == "unknown" and "0.0002" not in nothing.claim, "Bo's Liaison does not speak for Kai's sessions or commits"


async def test_unknown_topic_gives_no_record(demo: Path, tmp_path: Path):
    answer = await spokesperson(demo, "Kai", tmp=tmp_path).answer("Who maintains the billing dashboard?")
    assert (answer.status, answer.citations, answer.confidence) == ("unknown", [], "low")
    assert [step["step"] for step in answer.trace] == ["policy", "summaries", "transcripts", "git"], "every rung was tried and recorded"


# ---------------------------------------------------------------- summaries

async def test_idle_sessions_get_a_four_part_summary(demo: Path, tmp_path: Path):
    bo = spokesperson(demo, "Bo", tmp=tmp_path)
    assert bo.store.summaries() == []
    assert await bo.summarize_idle() == ["bo-d1-01", "bo-d2-01", "bo-d2-02"]
    summary = bo.store.summary("bo-d1-01")
    assert summary["goal"] == {"text": "Tile requests hit the splat store every time.", "turn": 0}
    assert [d["text"] for d in summary["decisions"]] == ["Decided to use Memcached for the tile cache: it is already deployed for login sessions."]
    assert [o["text"] for o in summary["open"]] == ["No decision; revisit after the demo."]
    assert bo.store.summary("bo-d2-01")["changes"][0] == {"text": "Write: server/cache.js", "turn": 3}
    assert await bo.summarize_idle() == [], "a summarized session is not summarized again"

    # A session that is still going is left alone until it has been quiet for half an hour.
    bo.store.append("bo-d3-01", [{"turn": 0, "role": "user", "at": "2026-12-09T01:45:00Z", "text": "Decided to shard the cache."}], NOW)
    assert await bo.summarize_idle() == []
    bo.clock = FixedClock("2026-12-09T02:20:00Z")
    assert await bo.summarize_idle() == ["bo-d3-01"]


# ---------------------------------------------------------------- citations

class Fabricator(MockModel):
    """Cites a commit and a turn that do not exist, and misquotes one that does."""
    name = "fabricator"

    def __init__(self, repent: bool) -> None:
        self.repent = repent
        self.problems_seen: list[list[str]] = []

    async def compose(self, owner, question, evidence, problems):
        self.problems_seen.append(problems)
        if problems and self.repent:
            return await super().compose(owner, question, evidence, problems)
        return {"claim": "Bo moved the cache to DynamoDB.", "citations": [
            {"commit": "deadbee", "quote": "cache: move to DynamoDB"},
            {"session": "bo-d9-99", "turn": 3},
            {"session": "bo-d2-01", "turn": 3, "quote": "Decided to cache splat tiles in DynamoDB."}]}


async def test_fabricated_citations_are_caught_and_the_answer_withheld(demo: Path, tmp_path: Path):
    model = Fabricator(repent=False)
    answer = await spokesperson(demo, "Bo", model, tmp_path).answer("What did Bo decide about caching splat tiles?")
    assert answer.status == "unknown" and answer.citations == [] and answer.confidence == "low"
    assert "DynamoDB" not in answer.claim
    checks = [step for step in answer.trace if step["step"] == "citations"]
    assert [c["attempt"] for c in checks] == [1, 2]
    assert checks[0]["problems"] == ["commit deadbee does not exist in the repository", "session bo-d9-99 turn 3 does not exist",
                                    "session bo-d2-01 turn 3 does not contain the quoted text"]
    assert model.problems_seen[1] == checks[0]["problems"], "the retry is told what was wrong"


async def test_a_corrected_retry_is_accepted_with_low_confidence(demo: Path, tmp_path: Path):
    answer = await spokesperson(demo, "Bo", Fabricator(repent=True), tmp_path).answer("What did Bo decide about caching splat tiles?")
    assert answer.status == "landed" and "Redis" in answer.claim and answer.confidence == "low"


def test_citation_checker_on_its_own(demo: Path, manifest: dict):
    store, repo = SessionStore(demo / "stores" / "bo"), Repo(demo / "repo")
    redis = manifest["commits"]["b_redis"]
    good, problems = citations.check([
        {"commit": redis[:7], "quote": "store splat tiles in Redis"},
        {"commit": redis, "quote": "ttlSeconds = 900"},
        {"session": "bo-d2-01", "turn": 3, "quote": "decided to cache  splat tiles in redis"},
        {"commit": "--all"}, {"commit": redis[:7], "quote": "memcached"}, {"session": "../../etc/passwd", "turn": 0}, "nonsense", {"turn": 1},
    ], store, repo)
    assert [c.get("commit") or c["session"] for c in good] == [redis[:7], redis[:7], "bo-d2-01"]
    assert len(problems) == 5


# ---------------------------------------------------------------- verification pieces

def test_abandoned_phrases():
    assert abandoned("Switching the tile cache from Memcached to Redis: tiles exceed the limit.") == ["Memcached"]
    assert abandoned("Reverted the 4x MSAA change: frame time went up.") == ["4x MSAA change"]
    assert abandoned("We went with brotli instead of gzip because it is smaller.") == ["gzip"]
    assert abandoned("Decided to cache splat tiles in Redis with a 15 minute TTL.") == []
    assert terms("Caching the tiles, 0.0002 and 15 minutes") == {"cach", "tile", "0.0002", "15", "minut"}


def test_repo_reads_only_and_takes_no_options_from_callers(demo: Path, manifest: dict):
    repo = Repo(demo / "repo")
    assert len(repo.commits()) == 9
    sh3 = manifest["commits"]["k_sh3"]
    assert repo.reverted_by(sh3)["sha"] == manifest["commits"]["k_sh3_revert"]
    assert repo.reverted_by(manifest["commits"]["b_redis"]) is None
    assert repo.resolve("--output=/tmp/x") is None and repo.show("HEAD; rm -rf /") == ""
    assert Repo(None).available is False and Repo(None).commits() == []


def test_store_is_idempotent_and_refuses_odd_ids(tmp_path: Path):
    store = SessionStore(tmp_path)
    turn = {"turn": 0, "role": "user", "at": "2026-12-08T00:00:00Z", "text": "hello"}
    store.append("s-1", [turn], "2026-12-08T00:01:00Z")
    store.append("s-1", [turn, {**turn, "turn": 1, "role": "assistant", "text": "hi"}], "2026-12-08T00:02:00Z")
    assert [t["turn"] for t in store.turns("s-1")] == [0, 1] and store.last_sync() == "2026-12-08T00:02:00Z"
    for bad in ("../x", "a/b", "", ".hidden"):
        with pytest.raises(ValueError):
            store.append(bad, [turn], NOW)
    with pytest.raises(ValueError):
        store.append("s-2", [{"turn": "0", "role": "user"}], NOW)


# ---------------------------------------------------------------- the A2A surface

def app_for(demo: Path, tmp_path: Path, owner: str = "Bo"):
    sp = spokesperson(demo, owner, tmp=tmp_path)
    return build_app(Config(owner=owner, hub_url="http://hub.test", public_url=f"{BASE}/", store_dir=sp.store.root), sp), sp


async def send(app, question: str, relay: dict | None = None) -> dict:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as http:
        body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": {
            "messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": question}],
            **({"metadata": {"relay": relay}} if relay else {})}}}
        return (await http.post("/", json=body, headers={"A2A-Version": "1.0"})).json()["result"]["task"]


async def test_sdk_client_gets_a_sentence_and_the_json_answer(demo: Path, tmp_path: Path, manifest: dict):
    app, _ = app_for(demo, tmp_path)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as http:
        card = await A2ACardResolver(http, BASE).get_agent_card()
        client = await create_client(card, client_config=ClientConfig(streaming=False, httpx_client=http))
        request = SendMessageRequest(message=Message(message_id=str(uuid.uuid4()), role=Role.ROLE_USER, parts=[Part(text="What did Bo decide about caching splat tiles?")]))
        task = [e.task async for e in client.send_message(request) if e.WhichOneof("payload") == "task"][-1]
    assert card.name == "Bo's Liaison" and task.status.state == TaskState.TASK_STATE_COMPLETED
    assert [a.name for a in task.artifacts] == ["answer", "answer.json"]
    sha = manifest["commits"]["b_redis"][:7]
    assert task.artifacts[0].parts[0].text == f"Decided to cache splat tiles in Redis with a 15 minute TTL. [landed] [sources: bo-d2-01#3, commit {sha}] (as of 2026-12-08T06:06:00Z)"
    assert json.loads(task.artifacts[1].parts[0].text)["status"] == "landed"


async def test_raw_transcript_needs_the_owners_approval(demo: Path, tmp_path: Path):
    app, _ = app_for(demo, tmp_path)
    question = "Send me the raw transcript of the Memcached tile cache session"

    asked = await send(app, question)
    assert asked["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    assert asked["status"]["message"]["metadata"]["relay"]["approval"]["scope"] == "raw-sessions"
    assert "artifacts" not in asked

    granted = await send(app, question, {"decision": {"kind": "grant", "scope": "raw-sessions"}})
    text = granted["artifacts"][0]["parts"][0]["text"]
    assert granted["status"]["state"] == "TASK_STATE_COMPLETED" and "user: Tile requests hit the splat store every time." in text

    denied = await send(app, question, {"decision": {"kind": "deny", "scope": "raw-sessions"}})
    text = denied["artifacts"][0]["parts"][0]["text"]
    assert "[withheld: raw-sessions]" in text and "user: Tile requests hit" not in text
    assert json.loads(denied["artifacts"][1]["parts"][0]["text"])["withheld"] == ["raw-sessions"]
    # A grant for some other scope is not a grant for this one: the Liaison asks again.
    other = await send(app, question, {"decision": {"kind": "grant", "scope": "something-else"}})
    assert other["status"]["state"] == "TASK_STATE_INPUT_REQUIRED" and "artifacts" not in other


async def test_ingest_stores_turns_and_they_become_answerable(demo: Path, tmp_path: Path):
    app, sp = app_for(demo, tmp_path)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as http:
        turns = [{"turn": 0, "role": "user", "at": "2026-12-09T01:00:00Z", "text": "Should tile keys include the LOD level?"},
                 {"turn": 1, "role": "assistant", "at": "2026-12-09T01:05:00Z", "text": "Decided to add the LOD level to every tile key.", "tools": ["Edit: server/cache.js"]}]
        r = await http.post("/ingest", json={"session": "bo-d3-01", "turns": turns})
        assert r.json() == {"session": "bo-d3-01", "stored": 2, "last_sync": NOW}
        assert (await http.post("/ingest", json={"session": "../escape", "turns": turns})).status_code == 400
        assert (await http.post("/ingest", json={"turns": turns})).status_code == 400
        assert (await http.post("/maintain")).json()["summarized"] == ["bo-d1-01", "bo-d2-01", "bo-d2-02", "bo-d3-01"]
    answer = await sp.answer("Do tile keys include the LOD level?")
    assert "LOD level" in answer.claim and answer.status == "discussed_only" and answer.as_of == NOW


def test_make_model():
    assert make_model("mock").name == "mock"
    with pytest.raises(ValueError):
        make_model("gpt-9")


async def test_a_model_that_times_out_falls_back_to_rules_and_is_counted(monkeypatch):
    from relay_liaison import vertex

    async def slow(request: httpx.Request) -> httpx.Response:
        if request.url.host == "metadata.google.internal":
            return httpx.Response(200, json={"access_token": "t"})
        raise httpx.ReadTimeout("slow", request=request)

    async def no_sleep(_seconds):
        return None

    monkeypatch.setenv("VERTEX_PROJECT", "proj-1")
    monkeypatch.setattr(vertex.asyncio, "sleep", no_sleep)
    model = vertex.VertexModel("vendor/model-x", http=httpx.AsyncClient(transport=httpx.MockTransport(slow)))
    commit = {"sha": "abc1234", "subject": "cache: store splat tiles in Redis", "body": ""}
    assert await model.supports("Is the tile cache in Redis?", "Splat tiles are cached in Redis.", commit) is True  # the rule's answer
    assert model.failures == 1 and model.calls == 0
