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
| A relay can stay spec-conformant so callers see a normal A2A agent | Unverified | Spike: official A2A SDK client talks to an SDK server through the hub proxy without custom fields |
| Cloud Run Instances can be restricted so only the hub's service account can invoke them | Unverified | Spike: deploy one Instance with restricted invoker, call it with and without the hub's ID token. A3 used a public URL plus API key, so this path is untested |
| Hermes has no built-in A2A server, so an adapter is needed | Verified 2026-12-08 | `grep -rIli a2a` over the Hermes v0.22.7 checkout finds only lock files and unrelated strings |

## Accepted costs

The hub operator can read A2A content. The hub is a single point of failure. Both are
stated in the design's limitations.

## What would reverse this

The conformance spike fails (relay needs non-standard fields), or hub latency dominates
answer time in evaluation.
