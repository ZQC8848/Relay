# The hub owns every A2A task and holds long approvals itself

**2026-12-08 ・ status: standing ・ scope: how the hub handles A2A requests between members, and where a task waits for its owner's approval**

## What forced the choice

The S2 spike showed that Hermes parks a run for `approvals.timeout` seconds and then
denies. An owner in another time zone answers hours later, so a parked Liaison run cannot
carry the wait. The S1 spike showed a byte-for-byte relay works, but a relay has no state
of its own to hold a task in.

## Decision

The hub is the A2A server that callers talk to. It creates the task, stores it, runs its
policy pipeline, and then calls the target Liaison as an A2A client. Task ids and task
state belong to the hub.

When a Liaison needs its owner's approval it finishes its run and returns input-required
with a description of what it wants to disclose. The hub keeps the task at input-required
for as long as it takes. When the owner decides, the hub starts a fresh Liaison run that
carries the decision: a grant, or a denial that produces a narrowed answer. Requests left
unanswered past their time limit are rejected and the asker is told.

Only a person may decide. The hub issues two kinds of credential, one for a member and
one for that member's Liaison, and the approval endpoint accepts the member's only. A
follow-up message from the asker never counts as a decision.

## Why not the alternatives

| Alternative | Its case | Why not |
|---|---|---|
| Pass-through relay (what S1 tested) | Smallest hub; the Liaison's own task ids reach the caller | No place to hold a task while the Liaison is down or the owner is away; a redeployed Liaison loses its in-memory tasks |
| Park the Hermes run with a very long `approvals.timeout` | No second run, one continuous reasoning trace | Holds a worker for hours; lost on any restart or redeploy; a Cloud Run Instance restart is routine |
| Let the Liaison approve through the hub with its own credential | One credential per member | A Liaison that was talked into it by injected text could approve its own disclosure |

## What this rests on

| Assumption | Status | Evidence, or the check that would settle it |
|---|---|---|
| A hand-written JSON-RPC server in Node is accepted by the official SDK client | Verified 2026-12-08 | `hub/test/a2a.sdk.test.py` drives the hub with a2a-sdk 1.4.1: send, get, cancel, streaming, input-required and the approval path |
| A second Liaison run with a grant gives as good an answer as a resumed one | Unverified | Compare on the evaluation scenarios once Hermes is wired in; the mock Liaison cannot show this |
| A Liaison cannot reach its owner's member credential | Unverified | Depends on how the Discord approval handler is isolated from the agent inside the Instance; settle when approvals are built |

## Accepted costs

Each approved disclosure costs two Liaison runs. The hub stores the content of every task.
The hub must speak A2A itself instead of forwarding bytes, so protocol changes land in the
hub's code.

## What would reverse this

Hermes gains a durable, restart-safe pause, or the two-run answers measure clearly worse
than resumed ones.
