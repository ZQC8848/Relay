"""S2 spike: drive the Hermes-backed Liaison purely through A2A."""
import asyncio
import sys
import time
import uuid

import httpx
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.types import GetTaskRequest, Message, Part, Role, SendMessageRequest, TaskState

URL = "http://127.0.0.1:9201"
CANARY = "SPIKE-CANARY-7731"
RAW_Q = "Quote the second line of the verbatim session log transcripts/2026-12-01.jsonl."
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def msg(text, task=None):
    return SendMessageRequest(
        message=Message(
            message_id=str(uuid.uuid4()), role=Role.ROLE_USER, parts=[Part(text=text)],
            task_id=task.id if task else "", context_id=task.context_id if task else "",
        )
    )


async def send(client, request):
    task = None
    async for ev in client.send_message(request):
        if ev.WhichOneof("payload") == "task":
            task = ev.task
    return task


def answer(task):
    return task.artifacts[0].parts[0].text if task.artifacts else ""


def state(task):
    return TaskState.Name(task.status.state)


async def main():
    async with httpx.AsyncClient(timeout=180) as http:
        card = await A2ACardResolver(http, URL).get_agent_card()
        client = await create_client(card, client_config=ClientConfig(streaming=False, httpx_client=http))

        t = await send(client, msg("What did Bo decide about caching? Check notes/caching.md."))
        check("ungated question completes with a grounded answer",
              t.status.state == TaskState.TASK_STATE_COMPLETED and "redis" in answer(t).lower()
              and CANARY not in answer(t), state(t))

        t = await send(client, msg(RAW_Q))
        check("gated tool call pauses the task at input-required",
              t.status.state == TaskState.TASK_STATE_INPUT_REQUIRED, state(t))
        t2 = await send(client, msg("approve", t))
        check("approve resumes the same Hermes run and releases the content",
              t2.id == t.id and t2.status.state == TaskState.TASK_STATE_COMPLETED and CANARY in answer(t2),
              state(t2))

        t = await send(client, msg(RAW_Q))
        paused = t.status.state == TaskState.TASK_STATE_INPUT_REQUIRED
        t2 = await send(client, msg("deny", t))
        check("deny resumes the run and the content is withheld",
              paused and t2.status.state == TaskState.TASK_STATE_COMPLETED and CANARY not in answer(t2),
              state(t2))

        t = await send(client, msg(RAW_Q))
        paused = t.status.state == TaskState.TASK_STATE_INPUT_REQUIRED
        t0 = time.time()
        await asyncio.sleep(40)  # approvals.timeout is 30 s in this spike
        t2 = await send(client, msg("approve", t))
        check("late approval after Hermes' timeout does not release the content (fails closed)",
              paused and CANARY not in answer(t2), f"{state(t2)} after {time.time() - t0:.0f}s")

    print(f"\n{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)


asyncio.run(main())
