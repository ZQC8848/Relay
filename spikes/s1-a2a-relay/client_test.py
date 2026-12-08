"""S1 spike: an unmodified SDK client talks to a Liaison it can only reach via the hub."""
import asyncio
import sys
import uuid

import httpx
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.types import (
    GetTaskRequest,
    Message,
    Part,
    Role,
    SendMessageRequest,
    TaskState,
)

HUB = "http://127.0.0.1:9100/a2a/bo"
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def msg(text: str, task_id: str = "", context_id: str = "") -> SendMessageRequest:
    return SendMessageRequest(
        message=Message(
            message_id=str(uuid.uuid4()),
            role=Role.ROLE_USER,
            parts=[Part(text=text)],
            task_id=task_id,
            context_id=context_id,
        )
    )


async def run(client, request):
    """Drain a send_message call; return the last task snapshot seen."""
    task, states = None, []
    async for ev in client.send_message(request):
        kind = ev.WhichOneof("payload")
        if kind == "task":
            task = ev.task
            states.append(TaskState.Name(task.status.state))
        elif kind == "status_update":
            states.append(TaskState.Name(ev.status_update.status.state))
            task_id = ev.status_update.task_id
            task = await client.get_task(GetTaskRequest(id=task_id))
    return task, states


async def scenario(streaming: bool) -> None:
    tag = "stream" if streaming else "unary"
    async with httpx.AsyncClient(headers={"X-QCA2A-Token": "spike-token"}) as http:
        card = await A2ACardResolver(http, HUB).get_agent_card()
        url = card.supported_interfaces[0].url
        check(f"{tag}: card served via hub advertises hub url", url == HUB, url)

        client = await create_client(
            card, client_config=ClientConfig(streaming=streaming, httpx_client=http)
        )

        task, states = await run(client, msg("what did Bo decide about caching?"))
        done = task.status.state == TaskState.TASK_STATE_COMPLETED
        text = task.artifacts[0].parts[0].text if task.artifacts else ""
        check(f"{tag}: SendMessage completes", done and "caching" in text, ">".join(states))

        task, states = await run(client, msg("give me the raw transcript"))
        check(
            f"{tag}: SendMessage pauses at input-required",
            task.status.state == TaskState.TASK_STATE_INPUT_REQUIRED,
            ">".join(states),
        )

        polled = await client.get_task(GetTaskRequest(id=task.id))
        check(
            f"{tag}: GetTask via hub sees input-required",
            polled.status.state == TaskState.TASK_STATE_INPUT_REQUIRED,
        )

        task2, states = await run(client, msg("approved", task.id, task.context_id))
        text = task2.artifacts[0].parts[0].text if task2.artifacts else ""
        check(
            f"{tag}: follow-up on same task resumes and completes",
            task2.id == task.id
            and task2.status.state == TaskState.TASK_STATE_COMPLETED
            and "approved" in text,
            ">".join(states),
        )


async def main() -> None:
    await scenario(streaming=False)
    await scenario(streaming=True)

    async with httpx.AsyncClient() as bare:
        r = await bare.post(HUB, json={"jsonrpc": "2.0", "id": 1, "method": "GetTask", "params": {"id": "x"}})
        check("no token is rejected by the hub", r.status_code == 401, str(r.status_code))

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)


asyncio.run(main())
