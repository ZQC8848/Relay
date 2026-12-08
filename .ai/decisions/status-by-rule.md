# The model writes the claim; rules decide its status and check its citations

**2026-12-08 ・ status: standing ・ scope: what a Liaison's model is trusted with when it answers (`liaison/relay_liaison/spokesperson.py`, `retrieval/`)**

## What forced the choice

An answer says whether something landed, was only discussed, or was reversed, and cites
sessions and commits. The model reads text written by teammates, so it can be wrong and it
can be steered. The parts of an answer that others will act on should not rest on it.

## Decision

The model has four narrow jobs: summarize a session, say whether evidence is enough, write
a claim with citations, and say whether one commit implements one claim. Everything else is
code. Citations are accepted only if the session turn or commit exists and contains the
quoted text; a failed check is retried once with the problems named, then the answer is
withheld. The status label is computed: reversed if a later statement gives up the thing
asked about or `git revert` undid its commit, landed if a standing commit implements it,
discussed only otherwise.

Session history reaches a Liaison through the hub (`POST /ws/:id/sessions`), because a
Liaison accepts calls from the hub's service account only. The owner's client normalizes
and redacts first; the hub redacts again and keeps an audit line, not the content.

## Why not the alternatives

| Alternative | Its case | Why not |
|---|---|---|
| Ask the model for the status label | Handles phrasing the rules do not anticipate | The label is the part a colleague acts on; a fabricated "landed" is the failure this project exists to prevent |
| Upload sessions straight to the Liaison or its bucket | The hub never sees work history, even in passing | Needs a second public entry point per member, or cloud credentials on every laptop; the hub is already the one authenticated door |

## What this rests on

| Assumption | Status | Evidence, or the check that would settle it |
|---|---|---|
| Fabricated citations are caught | Verified 2026-12-08 | `liaison/tests/test_liaison.py`: a model citing a missing commit, a missing turn and a misquote is refused twice and the answer withheld |
| The rules label the three cases correctly | Verified on the demo history only | `eval/run_gold.py` 10/10 on mock and on DeepSeek. The first real-model run got 9/10: an answer that already described the reverted state had no supporting commit and was labelled discussed only; the revert rule in `git_verify.py` was added for it |
| The reversal phrase patterns generalize | Unverified | They are a short list of English phrasings. Measure on replayed history |

## Accepted costs

With a real model the claim sentence can describe the state before a reversal while the
label says reversed; the rendered answer adds what undid it, but the sentence is not
rewritten. Approved transcript requests return the whole cited session.

## What would reverse this

Rule-computed labels measure worse than model-judged ones on replayed history by a margin
that outweighs the loss of a checkable basis.
