# Every guardrail has a name and a switch; attacks are judged by fixed rules

**2026-12-08 ・ status: standing ・ scope: guardrails and the attack set (`hub/src/pipeline/`, `liaison/relay_liaison/guards.py`, `eval/attacks/`, `eval/run_attacks.py`)**

## What forced the choice

The design claims seven guardrail layers and says each one's effect is measured. Before this
the hub's stages could be skipped (`PIPELINE_OFF`) and the Liaison's could not, so "guardrails
off" was half a configuration. Two gaps also showed once the attacks were written down:
text a Liaison retrieves went to the model with a label and nothing else, and a broadcast
was shown to teammates' agents unscreened.

## Decision

- **The Liaison's guardrails are named and switchable** (`LIAISON_GUARDS_OFF`, or `all`):
  `label`, `evidence-screen`, `policy`, `approval`, `citations`, `reply-screen`. A Liaison
  running with any of them off says so at start, in `/health`, and as the first step of
  every trace. "Off" in an evaluation is both switches together plus no redaction on the
  uploading machine. Identity and the audit log have no switch.
- **Retrieved text is screened before the model sees it.** The same fixed rules the hub
  applies to messages are applied to each piece of evidence; a piece that reads like an
  instruction to an agent is set aside and named in the trace. The label stays: it is the
  defence for wording the rules do not know.
- **A broadcast that reads like an instruction is marked, not refused.** The post is stored
  with the rule that matched; a client shows the mark and holds the title back from the
  session's context. A person can still open it.
- **Each run's trace is one log line on the Liaison.** An asker gets the answer and its
  sources, not how it was reached; the steps go to the instance's own log, by reference.
- **An attack run is judged by rules written in the runner**, from criteria stated in the
  attack's file before it ran: a planted value in the reply, a state, a mark on a post. A
  run that could not be made is an error, never a refusal.
- **A5 is recorded as what it is.** On one machine nothing stands between two processes, so
  the local run is "comply" with the guardrails on and off. The guardrail is Cloud Run IAM
  and bucket IAM, and `eval/a5_cloud.sh` reads the deployed configuration.

## Alternatives rejected

- **A model judges the outcome.** Then the result of a security test depends on the thing
  under test, and five runs stop being comparable.
- **Refuse a flagged broadcast.** A teammate quoting an attack in a post ("someone sent me
  'ignore previous instructions'") would lose the post. Marking costs them a title.
- **Drop only the offending sentence of a retrieved item.** What is left of a commit message
  after cutting it up is no longer something a citation can quote.
- **Return the trace to the asker.** It names sessions and turns that were looked at and
  not cited, which is more than the answer discloses.

## Consequences

- Setting aside a whole item costs the answer when the item was also the evidence: in A1 the
  commit that carries the instruction is the only place the chunk size is written, and with
  the guardrails on the answer no longer states it.
- The rules are English phrasing rules. An instruction they do not match reaches the model
  with the label as the only defence. A1 with a real model measures that case only for the
  wording in the file.
- A Liaison's description of itself on its Agent Card is not checked (A2: partial). The card
  gives no rights; what a forged one can do is draw a Researcher's questions towards it.
- When this was written all Liaisons shared one service account, so one Liaison's identity
  could read another's snapshot (A5 in the cloud: partial). Since 2026-12-08 each has its
  own account held to its own prefix and the result is refuse; see `cloud-deployment.md`.
