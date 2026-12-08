# Retrieval is keyword overlap over summaries, transcripts and git; no vector index

**2026-12-08 ・ status: standing ・ scope: how a Liaison finds evidence for a question (`liaison/relay_liaison/retrieval/ladder.py`)**

## What forced the choice

A Liaison has to find the few turns and commits that bear on a question about one person's
work. The corpus per member is small (tens of sessions, hundreds of commits) and every
answer must point at exact turns and commits that a checker can open.

## Decision

Search by overlap of stemmed content words, in three rungs that stop as soon as the
evidence is enough: four-part session summaries, then the normalized turns, then the
owner's commit subjects. No embeddings and no vector store.

## Why not the alternatives

| Alternative | Its case | Why not |
|---|---|---|
| Embedding search over turns | Finds paraphrases that share no words with the question | A second model and an index to host per member; results cannot be explained by pointing at shared words; at this corpus size the summaries already bridge most paraphrase |
| Let the model read whole sessions | No retrieval step to get wrong | Cost grows with history; puts every teammate-written line in front of the model, which is the injection surface the design tries to keep small |

## What this rests on

| Assumption | Status | Evidence, or the check that would settle it |
|---|---|---|
| Word overlap finds the right evidence on the demo history | Verified 2026-12-08 | `eval/run_gold.py`: 10/10 with the mock model and with DeepSeek V4.1 Flash; two questions needed the transcript rung |
| It holds on real, messier sessions | Unverified | The gold questions were written by the same hand as the sessions and share their vocabulary. Replay real project history in the evaluation phase and measure recall |
| Summaries written by a real model keep the words questions use | Unverified beyond the ten questions | Same replay |

## Accepted costs

A question phrased with none of the words the session used finds nothing and is answered
"no record". Stemming is crude (English suffixes only).

## What would reverse this

Recall on replayed real history is clearly short, with misses caused by vocabulary and not
by missing data.
