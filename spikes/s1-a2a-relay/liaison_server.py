"""S1 spike: a stand-in Liaison that speaks A2A v1.0 through the official SDK.

The agent card advertises the HUB url, not this process's own address, so a
spec-following client never learns where the Liaison really lives.
"""
import os

import uvicorn
from a2a.helpers.proto_helpers import new_task_from_user_message, new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandlerV2
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Part,
)
from starlette.applications import Starlette

HUB_URL = os.environ.get("HUB_PUBLIC_URL", "http://127.0.0.1:9100/a2a/bo")
PORT = int(os.environ.get("LIAISON_PORT", "9101"))


class SpikeExecutor(AgentExecutor):
    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        text = context.get_user_input()
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        resumed = context.current_task is not None
        if not resumed:
            # v1.0 handler requires the Task itself before any status update.
            await event_queue.enqueue_event(new_task_from_user_message(context.message))
        await updater.start_work()

        if resumed:
            # Second call on the same task: the owner's decision arrived.
            await updater.add_artifact(
                [Part(text=f"resumed with: {text}")], name="answer"
            )
            await updater.complete()
            return

        if "raw transcript" in text.lower():
            await updater.requires_input(
                new_text_message(
                    "Owner approval needed before sharing raw transcript.",
                    context_id=context.context_id,
                    task_id=context.task_id,
                )
            )
            return

        await updater.add_artifact([Part(text=f"answer to: {text}")], name="answer")
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        await TaskUpdater(event_queue, context.task_id, context.context_id).cancel()


card = AgentCard(
    name="Bo's Liaison (spike)",
    description="Answers questions about Bo's work on Bo's behalf.",
    version="0.0.1",
    supported_interfaces=[
        AgentInterface(url=HUB_URL, protocol_binding="JSONRPC", protocol_version="1.0")
    ],
    capabilities=AgentCapabilities(streaming=True),
    default_input_modes=["text/plain"],
    default_output_modes=["text/plain"],
    skills=[
        AgentSkill(
            id="ask",
            name="Ask about Bo's work",
            description="Question answering over Bo's project memory.",
            tags=["qa"],
        )
    ],
)

handler = DefaultRequestHandlerV2(
    agent_executor=SpikeExecutor(), task_store=InMemoryTaskStore(), agent_card=card
)
app = Starlette(
    routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")]
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
