"""The Liaison as an A2A v1.0 agent, built on the official SDK."""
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
from .spokesperson import Spokesperson


class LiaisonExecutor(AgentExecutor):
    def __init__(self, spokesperson: Spokesperson) -> None:
        self.spokesperson = spokesperson

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        # A2A v1.0: the Task itself must be published before its first status update.
        await event_queue.enqueue_event(new_task_from_user_message(context.message))
        await updater.start_work()
        answer = await self.spokesperson.answer(context.get_user_input())
        await updater.add_artifact([Part(text=answer.render())], name="answer")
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
                description=f"Question answering over {config.owner}'s project notes.",
                tags=["qa"],
            )
        ],
    )


def build_app(config: Config, spokesperson: Spokesperson) -> Starlette:
    card = agent_card(config)
    handler = DefaultRequestHandlerV2(
        agent_executor=LiaisonExecutor(spokesperson), task_store=InMemoryTaskStore(), agent_card=card
    )

    async def health(_request):
        return JSONResponse({"ok": True, "owner": config.owner, "model": spokesperson.model.name})

    return Starlette(
        routes=[
            Route("/health", health),
            *create_agent_card_routes(card),
            *create_jsonrpc_routes(handler, "/"),
        ]
    )
