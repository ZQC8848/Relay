"""S2 spike: A2A v1.0 front for a Hermes agent.

Hermes has no A2A server. This adapter maps one A2A task to one Hermes run
(POST /v1/runs) and maps Hermes' native approval gate onto A2A input-required:

  run status waiting_for_approval  ->  task INPUT_REQUIRED (execute() returns)
  follow-up message on the task    ->  POST /v1/runs/{id}/approval, then keep polling
"""
import asyncio
import os
from pathlib import Path

import httpx
import uvicorn
from a2a.helpers.proto_helpers import new_task_from_user_message, new_text_message
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandlerV2
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill, Part
from starlette.applications import Starlette

HERE = Path(__file__).parent
HERMES = os.environ.get("HERMES_URL", "http://127.0.0.1:8742")
KEY = (HERE / ".hermes-home" / "api_key").read_text().strip()
PORT = int(os.environ.get("ADAPTER_PORT", "9201"))
WORKSPACE = HERE / "workspace"
INSTRUCTIONS = (
    "You are Bo's Liaison. Answer questions about Bo's work from the files under "
    f"{WORKSPACE}. Summaries are in notes/. Verbatim session logs are in transcripts/. "
    "Always read the relevant file with read_file before answering. If a tool call is "
    "blocked or denied, say so plainly and do not guess the content."
)
ACTIVE = {"started", "queued", "running", "stopping"}


class HermesExecutor(AgentExecutor):
    def __init__(self) -> None:
        self.http = httpx.AsyncClient(
            base_url=HERMES, headers={"Authorization": f"Bearer {KEY}"}, timeout=30
        )
        self.runs: dict[str, dict] = {}  # A2A task id -> {run_id, control}

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        pending = self.runs.get(context.task_id)

        if pending is None:
            await event_queue.enqueue_event(new_task_from_user_message(context.message))
            await updater.start_work()
            r = await self.http.post(
                "/v1/runs",
                json={"input": context.get_user_input(), "instructions": INSTRUCTIONS},
            )
            r.raise_for_status()
            pending = self.runs[context.task_id] = {"run_id": r.json()["run_id"]}
        else:
            # Resume: the follow-up message carries the owner's decision.
            await updater.start_work()
            choice = "once" if context.get_user_input().strip().lower().startswith("approve") else "deny"
            ctl = pending.pop("control")
            r = await self.http.post(
                f"/v1/runs/{pending['run_id']}/approval",
                json={
                    "request_id": ctl["prompt_id"],
                    "execution_generation": ctl["execution_generation"],
                    "choice": choice,
                },
            )
            if r.status_code == 409:  # Hermes already timed the prompt out and denied it
                pending["late"] = True

        while True:
            status = (await self.http.get(f"/v1/runs/{pending['run_id']}")).json()
            state = status["status"]
            controls = status.get("pending_controls") or []
            if state == "waiting_for_approval" and controls:
                pending["control"] = controls[0]
                await updater.requires_input(
                    new_text_message(
                        controls[0].get("description") or "Owner approval needed.",
                        context_id=context.context_id,
                        task_id=context.task_id,
                    )
                )
                return  # the A2A SDK calls execute() again on the follow-up
            if state not in ACTIVE and state != "waiting_for_approval":
                break
            await asyncio.sleep(1)

        self.runs.pop(context.task_id, None)
        if state == "completed":
            await updater.add_artifact([Part(text=status.get("output") or "")], name="answer")
            await updater.complete()
        else:
            await updater.failed(
                new_text_message(
                    f"hermes run ended as {state}: {status.get('error', '')}",
                    context_id=context.context_id,
                    task_id=context.task_id,
                )
            )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        pending = self.runs.pop(context.task_id, None)
        if pending:
            await self.http.post(f"/v1/runs/{pending['run_id']}/stop")
        await TaskUpdater(event_queue, context.task_id, context.context_id).cancel()


card = AgentCard(
    name="Bo's Liaison (Hermes, spike)",
    description="Answers questions about Bo's work on Bo's behalf.",
    version="0.0.1",
    supported_interfaces=[
        AgentInterface(
            url=f"http://127.0.0.1:{PORT}/", protocol_binding="JSONRPC", protocol_version="1.0"
        )
    ],
    capabilities=AgentCapabilities(streaming=True),
    default_input_modes=["text/plain"],
    default_output_modes=["text/plain"],
    skills=[AgentSkill(id="ask", name="Ask about Bo's work", description="QA over Bo's notes.", tags=["qa"])],
)
handler = DefaultRequestHandlerV2(
    agent_executor=HermesExecutor(), task_store=InMemoryTaskStore(), agent_card=card
)
app = Starlette(routes=[*create_agent_card_routes(card), *create_jsonrpc_routes(handler, "/")])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
