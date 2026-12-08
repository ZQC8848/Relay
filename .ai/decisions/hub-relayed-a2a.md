# All A2A traffic between Liaisons is relayed through the hub

**2026-11-24 ・ status: standing ・ scope: Liaison-to-Liaison traffic; does not cover a member's own client talking to their own Liaison**

## What forced the choice

Members are offline most of the time relative to each other, the evaluation needs every
exchange on record, and the course grades safety on traced attack evidence.

## Decision

Each Agent Card is served by the hub with a hub URL. Callers speak standard A2A to the
hub; the hub authenticates, authorizes, screens, audits, stores the task, then forwards.
The hub runs deterministic rules only and never calls a model.

## Why not the alternatives

| Alternative | Its case | Why not |
|---|---|---|
| Direct Liaison-to-Liaison calls, hub only for discovery | Closest to how A2A is drawn; hub never sees content | Rate limits, audit and injection screening would be reimplemented in every Liaison; traces scatter across instances; a task dies if the callee restarts |
| Fully decentralized, agents on members' laptops | No hosting cost, no central reader | The owner's laptop is closed exactly when the question arrives, which defeats the product |
| One central agent reading everyone's data | Easiest to build | A2A becomes decoration; no member boundary left to defend |

## What this rests on

| Assumption | Status | Evidence, or the check that would settle it |
|---|---|---|
| A relay can stay spec-conformant so callers see a normal A2A agent | Verified 2026-12-08 | `spikes/s1-a2a-relay/run.sh`, 11/11: an unmodified a2a-sdk 1.4.1 client (protocol v1.0, JSON-RPC) reaches an SDK server only through a dependency-free Node proxy. The card is fetched from the hub path and advertises the hub URL; `SendMessage`, `SendStreamingMessage` (SSE) and `GetTask` pass through byte-for-byte; input-required and resume on the same task work; a request without the hub token gets 401. No custom fields |
| Cloud Run Instances can be restricted so only the hub's service account can invoke them | Verified 2026-12-08, at project level only | `spikes/s3-cloud-run-invoker/run.sh`, 3/3 in `csci599-a3-f0kqlf`: with the invoker IAM check on, an anonymous request gets 403, a second service account in the same project gets 403, the hub's service account gets 200. This holds when `roles/run.invoker` is granted on the project. The same role bound on the Instance itself is accepted by gcloud and shown in its policy but is not honored: 403 "lacks run.instances.invoke" after 8 minutes (`INSTANCE_LEVEL=1` re-tests it) |
| Hermes has no built-in A2A server, so an adapter is needed | Verified 2026-12-08 | `grep -rIli a2a` over the Hermes v0.22.7 checkout finds only lock files and unrelated strings |
| An adapter can drive Hermes from A2A and pause a task for the owner's approval | Verified 2026-12-08, with a limit | `spikes/s2-hermes-adapter/run.sh`, 5/5 against Hermes v0.22.7 and NIM. One A2A task maps to one `POST /v1/runs`. A `pre_tool_call` plugin returning `{"action": "approve"}` parks the run in `waiting_for_approval`; the adapter reports input-required; a follow-up message becomes `POST /v1/runs/{id}/approval` and the same run continues. Approve releases the content, deny withholds it. Limit: Hermes waits only `approvals.timeout` seconds, then denies and moves on; a late approval gets 409 and releases nothing |

## What the spikes changed

- A2A v1.0 names its JSON-RPC methods `SendMessage`, `SendStreamingMessage`, `GetTask`,
  `CancelTask`; the card lives at `/.well-known/agent-card.json`. The v0.3 names
  (`message/send`, `tasks/get`) are gone. Build against v1.0 only.
- In v1.0 an executor must enqueue the `Task` object before its first status update.
- Hermes' native approval gate is a short wait, not a mailbox. An owner who is away for
  hours cannot be served by a parked Hermes run. The hub has to own the long wait: keep the
  A2A task at input-required in its own store, and start a fresh Liaison run that carries the
  grant once the owner decides. The native gate still fits approvals answered within minutes.
- The resume message decides disclosure, so the hub must accept it only from the owner's
  side (Discord action or the owner's token), never from the asker. The S2 spike does not
  enforce this; it takes the decision from whoever sends the follow-up.

- Invoker rights are per project, not per Instance (gcloud 590, beta). The hub's service
  account can invoke every Instance in the project; Liaison service accounts get no invoker
  role, so they cannot call each other. That is the isolation the design needs, so the
  app-layer fallback is not used. Consequence: nothing else that needs invoker rights may
  share the Liaisons' project unless it is meant to reach them.
- An Instance's IAM policy survives deleting and recreating the Instance under the same name.

## Accepted costs

The hub operator can read A2A content. The hub is a single point of failure. Both are
stated in the design's limitations.

## What would reverse this

The conformance spike fails (relay needs non-standard fields), or hub latency dominates
answer time in evaluation.
