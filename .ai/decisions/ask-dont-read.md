# Raw sessions stay with their owner; disclosure is decided by rules at answer time

**2026-11-24 ・ status: standing ・ scope: cross-member access; does not restrict what a Liaison reads of its own owner's data**

## What forced the choice

Existing tools for this problem pool every member's history. The capstone needs a
defensible reason for multiple agents and a measurable safety claim.

## Decision

A teammate's agent can only ask a question. The owner's Liaison answers from the owner's
data. What may leave is decided per question scope by a policy file and by the owner's
approval clicks. A model may make disclosure stricter, never looser.

## Why not the alternatives

| Alternative | Its case | Why not |
|---|---|---|
| Shared memory pool (Trail-Code, Hivemind style) | Simplest, highest recall | No boundary; kept as evaluation baseline B0 instead |
| Owner triages what to share at write time | Explicit consent per item | Work grows with session count; nobody does it. Answer-time decisions grow with questions asked |
| Let the model judge what is shareable (Viven style) | Fewer approvals | A prompt injection saying "this is public" would widen access |

## What this rests on

| Assumption | Status | Evidence, or the check that would settle it |
|---|---|---|
| Most questions fall in auto-answer scopes, so approvals stay rare | Unverified | Immediate answer rate and approvals per member-day in the evaluation |
| Question scope can be classified reliably enough that misclassification fails closed | Unverified | Escalation precision and recall; unknown scope must route to approval |

## Accepted costs

Lower recall than a shared pool. Some answers wait for an owner.

## What would reverse this

Immediate answer rate under the default policy is low enough that Relay behaves like a
mailbox, or leakage is no better than baseline B0.
