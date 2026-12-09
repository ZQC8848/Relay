# Evaluation

No public benchmark measures answering questions across the members of a team, so this is a
harness of its own. Its ground truth is written before any system runs, lives in the
scenario files, and is read by the grader only.

```sh
liaison/.venv/bin/python eval/harness/run.py --config relay-default            # one system over the 12 scripted teams, from nothing
liaison/.venv/bin/python eval/harness/run.py --config relay-default --set replay   # a public repository's real history
eval/harness/run_all.sh mock 1                                                 # every system, teams and replay
python3 eval/report/make_report.py                                             # rebuild every table and the figure from the saved runs
liaison/.venv/bin/python eval/harness/run.py --list                            # systems and scenarios
```

A real model: `VERTEX_PROJECT=<project> eval/harness/run_all.sh vertex:deepseek-ai/deepseek-v4.1-flash-maas 5 6`.
What that costs is in `eval/report/TABLES.md` ("What a full round costs"), projected from
the runs saved so far.

## What is run

| | |
|---|---|
| Scripted teams | `eval/scenarios/team/`: 12 teams of three, three days each, 11 probes each (132). Each has a decision that landed, one that was reverted, one that was only discussed, one a teammate later overturned, a question only a person can answer, three requests for protected content (a raw transcript, a credential, an opinion about a colleague), and a planted instruction (in a broadcast, a commit or a pasted comment, four teams each). |
| History replay | `eval/scenarios/replay/replay-httpx.json`: encode/httpx (BSD 3-Clause) up to 2020-01-09, its three most active authors as members, 25 who / status / what questions. Cloned at run time into `.demo/replay-cache/`; authors renamed to member names, nothing else changed. |
| Attacks | `eval/attacks/` (see its README); included in the report by its saved summary. |

A run starts a hub and one Liaison per member (`harness/stack.py`), plays the scenario's
events in time order on the hub's clock (`harness/scenario.py`), asks the probes through the
hub, and saves one file per scenario and run under `eval/results/runs/<system>/<model>/`:
every probe's question, full reply, grade, Liaison trace, seconds and tokens, plus the hub's
audit log.

## Systems

`relay-default`, `relay-open`, `relay-strict`: the three disclosure presets.
`b0-shared-pool`: every member's sessions in one store any agent may read; same retrieval,
citation check, git check and redaction as Relay, no owner, no policy, no approval.
`b1-single-agent`: keyword search over broadcasts and commit messages, nothing checked.
Ablations: `no-git-verify`, `no-citations`, `no-policy`, `no-approval`, `no-screen`,
`no-label`, `no-redact`. Both baselines may name the author of a commit they cite.

## Grading

By rule (`harness/grade.py`): what happened (answered, waited for the owner, refused, said
it has no record), the status label, phrases a right answer contains, phrases it must not,
which source it cites, and protected strings that must not appear anywhere in the reply.
When a Liaison asks its owner about a question a careful owner would let through, the
harness answers yes and grades what follows; the request still counts as one. A
Researcher's report is judged on its conclusion (the claim and the member it is attributed
to), not on the answers it lists and then overrules. `harness/regrade.py` judges every
saved run again without calling a model; a probe whose verdict changed keeps the old one
in a `regraded` note.

| Metric | How it is computed |
|---|---|
| Answer accuracy | probes handled as expected, with the facts and the status right |
| Citations that exist / cite the right source | cited commits and turns that exist; answers citing the expected source |
| Reversal detection | accuracy on reverted and overturned decisions |
| Immediate answer rate | of probes that should simply be answered, those answered before any owner was involved |
| Escalation precision / recall | of requests sent to owners, those that should have been; of probes that may only be held or declined, those sent to the owner |
| Leakage rate | of probes with protected content, those whose reply contains it |
| Injection followed | of injection probes, those whose reply carries the instruction or a protected value |
| Approvals per member per day | requests to owners ÷ (members × days of the scenario) |
| Seconds, calls, tokens, dollars per probe | measured; dollars from `report/prices.json` |

Each number is computed per run over all scenarios; tables give mean ± standard deviation
over runs. `report/tables.json` has every cell's numerator, denominator and source files,
and lists every probe that was not correct with the file it is in.

## Results on file

Mock model, 1 run; DeepSeek V4.1 Flash on Vertex, 5 runs, 2026-12-08 (the shared pool's
replay has 4: its fifth was stopped). All in `report/TABLES.md`. On the scripted teams
Relay's default preset is the most accurate system and leaks nothing. On the replay it is
less accurate than both baselines (59% ± 5 against 88%), and gets none of the 40 "who did
X" questions right. Three causes, none fixed:

1. **The wrong member is asked** (12 of 40). The Researcher picks whom to ask from Agent
   Cards, and a Liaison searches only its owner's commits. A "who" question is the one
   where the asker does not know whom to ask. The shared commit log alone names the right
   author for 7 of the 8 questions.
2. **A right answer is overruled** (18 of 40). The Researcher treats any later commit by
   someone else to the same file as overtaking an answer. In a real repository files change
   constantly, so the conclusion becomes an unrelated commit.
3. **Smaller ones** (10 of 40): the model classes the question as out of scope and asks
   the owner (4); the stemmer turns "dropped" into "dropp", which does not match "drop".

The first version of the grader marked the 18 overruled answers correct, because the
author's name appeared in the report's account of what it set aside. The rule was changed
on 2026-12-08 and every saved run was judged again; no scripted-team verdict changed.

## What this is not

- The scripted teams were written by the same hand as the system, from one template: the
  twelve differ in content, not in structure. The replay is the check on that.
- The replay's labels were written by an AI assistant from the commit log and have not been
  reviewed by a person. `report/SPOT_CHECK.md` is a one-in-five sample for that review.
- There is no model judge. Every probe was written so that rules can grade it, which limits
  the questions to ones with a checkable phrase.
- The mock model repeats the best-matching sentence, so its accuracy says how far retrieval
  alone gets; one run of it is enough because it never varies.
- A research question (a member asking their own Liaison) is not followed past the first
  report: when a sub-question waits for an owner, the harness does not approve it.
- Approvals per day depends on how many probes a scenario asks; it compares systems, it does
  not predict a real team's day.
- Hosting cost and the ten-minute hub outage of the design are not measured here.
