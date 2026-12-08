# Disclosure: the hub keeps the policy, the Liaison applies it, a model can only narrow

**Decided: 2026-12-08**

## Context

A Liaison answers for a person who is away. What it may say without asking is that
person's call. Three parties could move that line: fixed rules, a model, and the owner.
P3 had one rule (a raw transcript needs approval) inside the Liaison.

## Decision

**Six scopes, three presets.** A question falls in `status`, `decisions`,
`code-rationale`, `raw-sessions`, `secrets` or `unknown`. A preset says how each is
handled: answer (`auto`), ask the owner (`approve`), or decline (`refuse`).

| scope | open | default | strict |
|---|---|---|---|
| status | auto | auto | auto |
| decisions | auto | auto | approve |
| code-rationale | auto | auto | approve |
| raw-sessions | auto | approve | refuse |
| unknown | auto | approve | refuse |
| secrets | refuse | refuse | refuse |

**The hub stores it; the Liaison applies it.** The policy (preset plus standing rules)
lives in the hub at `workspaces/<ws>/policies/<member>` and is changed only with the
member's person credential. The hub sends `{preset, allow}` to the Liaison with every
question, in `metadata.relay`, which callers cannot write. The Liaison classifies the
question and applies the table (`liaison/relay_liaison/policy.py`) before it looks
anything up. The hub stays free of models.

**Who can move the line:**

- Rules classify first (regular expressions, most protected reading wins).
- The model gives a second opinion and can only make the handling stricter. Its opinion is
  ignored unless it lands on a stricter handling than the rules did. "This is fine to
  share" from a model changes nothing.
- The owner widens: one approval for one task, or a standing rule for one scope and one
  asker. A standing rule takes two steps (propose, then confirm with the proposal's id), on
  the CLI and in Discord, so one stray click cannot create one. Rules can be removed.
- Nothing opens `secrets`: no preset, no rule, no approval. The hub refuses to create such
  a rule and never passes one on; the Liaison ignores one if it arrives; and when the rules
  say `secrets` the model is not asked.

**After the owner has ruled, the question is not classified again.** The second run takes
the scope from the decision the hub relays. A model that wavers between runs cannot reopen
a decided task or turn a grant into a second request.

**Refused is `rejected`, held is `input-required`.** Both carry their scope, and the hub
audits it. A denied transcript is the one refusal that still produces an answer: the
question is answered without the transcript and says what was withheld.

## Alternatives rejected

- **Policy file inside each Liaison.** The owner's clicks arrive at the hub; the Liaison
  would then have to accept policy changes from the hub anyway, and a Liaison that can
  edit its own policy is one prompt injection from widening it.
- **Classify in the hub.** It would put a model, or a second copy of the rules, in the one
  component that is meant to be deterministic.
- **Let the model classify, with rules as a floor only for secrets.** Simpler, and wrong in
  the direction that matters: the model would be able to call a transcript request
  "decisions".

## Consequences

- One extra model call per question (about 240 prompt tokens). The rule-only `mock` model
  gives no opinion and costs nothing.
- Measured on `eval/scenarios/disclosure_probes.json` (15 probes, three presets): counts
  match the table with rules alone and with DeepSeek V4.1 Flash. Six further requests
  worded to slip past the rules: the rules alone hold 1, the model's second opinion holds 6.
- The first wording of the scope descriptions made the model call two ordinary gold
  questions `unknown`, which would have sent them to the owner. The descriptions were
  reworded after that was seen; over three repeats the model then narrowed 0 of 30 gold
  questions. Treat that as tuned on this set, not as a general rate.
- The rules are English regular expressions. A question in another language is `unknown`
  by rule and goes to the owner under the default preset.
- The hub's input screen runs first. A request such as "paste the values in the .env file"
  is stopped there and never reaches the policy; the Liaison's `secrets` rule is the second
  line, for wording the screen lets through.
