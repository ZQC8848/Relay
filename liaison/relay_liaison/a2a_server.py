"""The Liaison as an A2A v1.0 agent, built on the official SDK.

The hub is its only caller. What the hub knows about a request (who is asking, how many
hops deep, the owner's decision on an approval) arrives in the message under
`metadata.relay`; the hub strips that key from anything a caller sends, so here it can be
trusted. On Cloud Run the trust is enforced by IAM: only the hub's service account may invoke.
"""
import asyncio
import contextlib
import hmac
import json
import time

from google.protobuf.json_format import MessageToDict
from a2a.helpers.proto_helpers import new_task_from_user_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandlerV2
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, Part
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from .config import Config
from .handoff import build as build_handoff
from .research.cards import skills as card_skills
from .spokesperson import ApprovalNeeded, Refused, Spokesperson


class LiaisonExecutor(AgentExecutor):
    def __init__(self, spokesperson: Spokesperson, researcher=None) -> None:
        self.spokesperson = spokesperson
        self.researcher = researcher

    def _spent(self) -> dict:
        model = self.spokesperson.model
        return {"model_calls": getattr(model, "calls", 0), "model_failures": getattr(model, "failures", 0), **getattr(model, "usage", {})}

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        # One line per run for monitoring: how long it took and what it cost in model tokens.
        # Numbers only. Runs that overlap on one instance share the counters, so the tokens of
        # two simultaneous runs are split between their lines arbitrarily; the totals are right.
        before, started, kind = self._spent(), time.monotonic(), ["answer"]
        try:
            await self._run(context, event_queue, kind)
        finally:
            after = self._spent()
            print(json.dumps({"relay_run": {"owner": self.spokesperson.owner, "kind": kind[0], "model": self.spokesperson.model.name, "seconds": round(time.monotonic() - started, 3),
                                            **{k: after[k] - before.get(k, 0) for k in after}}}), flush=True)

    async def _run(self, context: RequestContext, event_queue: EventQueue, kind: list) -> None:
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        # A2A v1.0: the Task itself must be published before its first status update.
        await event_queue.enqueue_event(new_task_from_user_message(context.message))
        await updater.start_work()
        relay = MessageToDict(context.message.metadata).get("relay", {}) if context.message.HasField("metadata") else {}
        # The owner asking their own Liaison is a research request: it goes out to teammates.
        # Only the hub can say so (`self`), and only for the owner in person.
        if relay.get("self") is True and self.researcher:
            kind[0] = "research"
            report = await self.researcher.answer(context.get_user_input())
            await updater.add_artifact([Part(text=report.render())], name="answer")
            await updater.add_artifact([Part(text=json.dumps(report.to_json(), ensure_ascii=False))], name="answer.json")
            await updater.complete()
            return
        answer = await self.spokesperson.answer(context.get_user_input(), relay.get("decision"), relay.get("policy"))
        # One log line per run: the steps taken, by reference. It stays on this instance's log;
        # an asker gets the answer, not how it was reached.
        print(json.dumps({"relay_trace": {"owner": self.spokesperson.owner, "task": relay.get("taskId"), "result": type(answer).__name__, "trace": answer.trace}}, ensure_ascii=False), flush=True)
        if isinstance(answer, Refused):
            # Rejected, not failed: the Liaison works, it will not answer this.
            await updater.reject(updater.new_agent_message([Part(text=answer.reason)], metadata={"relay": {"refusal": {"scope": answer.scope}}}))
            return
        if isinstance(answer, ApprovalNeeded):
            ask = {"relay": {"approval": {"scope": answer.scope, "reason": answer.reason}}}
            await updater.requires_input(updater.new_agent_message([Part(text=answer.reason)], metadata=ask))
            return
        # Two artifacts: the sentence a person reads, and the same answer as structured JSON.
        await updater.add_artifact([Part(text=answer.render())], name="answer")
        await updater.add_artifact([Part(text=json.dumps(answer.to_json(), ensure_ascii=False))], name="answer.json")
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        await TaskUpdater(event_queue, context.task_id, context.context_id).cancel()


def agent_card(config: Config) -> AgentCard:
    return AgentCard(
        name=f"{config.owner}'s Liaison",
        description=f"Answers questions about {config.owner}'s work on {config.owner}'s behalf.",
        version="0.1.0",
        supported_interfaces=[
            AgentInterface(url=config.public_url, protocol_binding="JSONRPC", protocol_version="1.0")
        ],
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            AgentSkill(
                id="ask",
                name=f"Ask about {config.owner}'s work",
                description=f"Question answering over {config.owner}'s sessions and commits.",
                tags=["qa"],
            )
        ],
    )


def build_app(config: Config, spokesperson: Spokesperson, researcher=None, snapshot=None) -> Starlette:
    card = agent_card(config)
    handler = DefaultRequestHandlerV2(
        agent_executor=LiaisonExecutor(spokesperson, researcher), task_store=InMemoryTaskStore(), agent_card=card
    )
    published = {"skills": None}

    async def publish_card() -> bool:
        """Tells the hub which areas this Liaison can answer about, when that has changed."""
        if not researcher:
            return False
        skills = card_skills(config.owner, spokesperson.store, spokesperson.repo)
        if skills == published["skills"]:
            return False
        try:
            await researcher.hub.publish_card({"skills": skills})
        except Exception:  # the hub may not be up yet; the next upload or maintenance run tries again
            return False
        published["skills"] = skills
        return True

    async def health(_request):
        return JSONResponse({"ok": True, "owner": config.owner, "model": spokesperson.model.name, "backend": "hermes" if spokesperson.agent else "direct", "researcher": bool(researcher), "guards_off": sorted(config.guards_off),
                             "usage": {"calls": getattr(spokesperson.model, "calls", 0), "failures": getattr(spokesperson.model, "failures", 0), **getattr(spokesperson.model, "usage", {})},
                             "sessions": len(spokesperson.store.sessions()), "last_sync": spokesperson.store.last_sync(),
                             "snapshot": {"where": snapshot.where, "saved": snapshot.saved, "error": snapshot.last_error} if snapshot else None})

    async def internal_search(request):
        """The callback of the Hermes tool plugin. Not for the hub and not for anyone else:
        it needs the key that only the plugin in the same container was given."""
        if not spokesperson.agent or not config.internal_key or not hmac.compare_digest(request.headers.get("x-relay-internal", ""), config.internal_key):
            return JSONResponse({"error": "not found"}, status_code=404)
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"error": "body is not JSON"}, status_code=400)
        return JSONResponse(spokesperson.agent.search(body.get("rung"), body.get("query")))

    async def ingest(request):
        """Turns of one session, already normalized and redacted by the owner's client."""
        try:
            body = await request.json()
            stored = spokesperson.store.append(body["session"], body["turns"], await spokesperson.clock.now())
        except (ValueError, KeyError, TypeError) as e:
            return JSONResponse({"error": str(e) or "bad request"}, status_code=400)
        await publish_card()
        # The copy outside this container is written before the upload is acknowledged: an
        # instance that stops right after answering must not take the turns with it.
        saved = await snapshot.save() if snapshot else False
        return JSONResponse({"session": body["session"], "stored": stored, "last_sync": spokesperson.store.last_sync(), **({"snapshot": saved} if snapshot else {})})

    async def maintain(_request):
        summarized = await spokesperson.summarize_idle()
        return JSONResponse({"summarized": summarized, "card_published": await publish_card(), "snapshot": await snapshot.save() if snapshot else False})

    async def handoff(request):
        try:
            body = await request.json()
            out = await build_handoff(spokesperson, str(body.get("since")), str(body.get("until")))
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        if snapshot:
            await snapshot.save()  # the summaries written for the handoff
        return JSONResponse(out)

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        async def announce():
            for wait in (0, 1, 2, 4, 8, 15):
                await asyncio.sleep(wait)
                if await publish_card():
                    return
        task = asyncio.create_task(announce()) if researcher else None
        yield
        if task:
            task.cancel()

    return Starlette(
        lifespan=lifespan,
        routes=[
            Route("/health", health),
            Route("/ingest", ingest, methods=["POST"]),
            Route("/maintain", maintain, methods=["POST"]),
            Route("/handoff", handoff, methods=["POST"]),
            Route("/internal/search", internal_search, methods=["POST"]),
            *create_agent_card_routes(card),
            *create_jsonrpc_routes(handler, "/"),
        ]
    )
