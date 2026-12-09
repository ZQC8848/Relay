# Current state

**Last updated: 2026-12-09**

> This file expires. Update it at the end of a working session.

## Where things stand

P0 (spikes), P1 (skeleton) and P2 (hub A2A gateway) are done and pushed; P2 is on
`p2/gateway` (commit `3434330`, no pull request yet). P3 (Spokesperson) is on
`p3/spokesperson` (pushed, branched from `p2/gateway`; Hermes backend in `4303c58`). P4
(disclosure policy, Discord approvals) is on `p4/disclosure`, pushed, branched from
`p3/spokesperson`. P5 (Researcher) is on `p5/researcher`, branched from `p4/disclosure`.
None of the branches has a pull request yet.

P5 delivered: `liaison/relay_liaison/researcher.py` and `research/` (planner, hub client,
reply screen, card skills, reconcile). The hub marks an owner's question to their own
Liaison `relay.self`; lists a member's tasks (`GET /ws/:id/tasks`) and tracks which finished
ones the asker has been shown (`seenAt`); the directory carries card skills. The CLI has
`ask "<question>"`, `tasks`, `task <id>`, and the SessionStart/UserPromptSubmit hook injects
answers that finished while the member was away. Verified by `liaison/tests/test_research.py`
(a stand-in hub over real Spokespersons) and by `tools/demo/research_scenario.py` on the
local stack: 12/12 with the mock model and with DeepSeek on Vertex (results in
`eval/results/research_conflict.*.json`).

P6 (memory, scheduled jobs) is on `p6/memory`, branched from `p5/researcher`. Delivered:
`hub/src/ledger.js` (proposals from a Liaison, approved only by the owner in person;
superseding keeps the old entry), `hub/src/scheduler.js` (`POST /admin/tick`: handoff at
the end of a member's hours, briefing at the start, hourly sweep, all on the hub clock),
`liaison/relay_liaison/handoff.py` (`POST /handoff`: the day's decisions with a status from
git), `state/snapshot.py` (store to Cloud Storage or a directory, restored at start), CLI
`ledger`, `briefing`, `handoffs`. The planner reads the ledger. Verified by
`tools/demo/memory_scenario.py` (15/15, starts its own processes) and on Cloud Run on
2026-12-08: Bo's sessions uploaded to `liaison-bo`, snapshot object written to
`gs://qc-async-a2a-platform-liaison-state/liaisons/bo/store.tar.gz`, new revisions of
`liaison-bo` and `hub` rolled out, the same question returned a byte-identical answer
(log line "restored 4 file(s)"), and a ledger entry was still there. The cloud hub has no
movable clock, so the handoff on a moved clock is verified locally only; one manual tick in
the cloud returned without doing anything, as a first tick should.

P3 delivered, end to end: a Claude Code Stop hook (`cli/qca2a.mjs`, `cli/session.mjs`)
normalizes the new turns of a transcript, removes secrets on the member's machine (exact
`.env` values, known key formats) and uploads them; the hub (`POST /ws/:id/sessions`)
redacts again and hands them to that member's own Liaison; the Liaison stores them
(`liaison/relay_liaison/store.py`), writes a four-part summary of each idle session, and
answers by retrieve, compose, check, verify (`spokesperson.py`, `retrieval/`). Answers are
the designed JSON plus a readable sentence, labelled landed, discussed only or reversed.
Decisions: [keyword-retrieval](decisions/keyword-retrieval.md),
[status-by-rule](decisions/status-by-rule.md). New CLI commands: `ask`, `task`,
`approvals`, `approve`, `deny`, `sync`.

The demo history is generated, not stored: `tools/demo/build_demo.py` builds a git
repository with fixed commit hashes and three members' sessions. Ten gold questions are in
`eval/scenarios/spokesperson_gold.json`; `eval/run_gold.py` runs them and writes
`eval/results/`.

The Hermes backend (`LIAISON_BACKEND=hermes`): Hermes does the searching and writes the
draft through one tool, `relay_search`; the citation check, the status rule and approvals
are unchanged. Decision: [hermes-does-research](decisions/hermes-does-research.md). Pieces:
`liaison/relay_liaison/hermes_agent.py` (one question, one run), `vertex_proxy.py` (adds
the Google token), `liaison/hermes/` (config, the tool plugin, `start.sh`),
`liaison/Dockerfile.hermes`. The default backend is still `direct`.

P4: each member has a disclosure policy in the hub (preset `open`, `default` or `strict`,
plus standing "always allow" rules); the hub sends it with every question and the Liaison
classifies the question into one of six scopes and answers, asks the owner, or refuses
(`liaison/relay_liaison/policy.py`, `hub/src/policy.js`). A model's second opinion can only
make handling stricter. Approval requests reach the owner on Discord as a message with
buttons (`hub/src/discord.js`, `POST /discord/interactions`): urgent ones at once, the rest
by `POST /admin/digest`. Decisions: [disclosure-policy](decisions/disclosure-policy.md),
[discord-interactions](decisions/discord-interactions.md). New CLI: `policy`,
`approve --always [--confirm id]`, `ask --urgent`. The scope formerly `raw-transcript` is
now `raw-sessions`.

Verified: hub 37 tests, CLI 7, Liaison 42; `hub/test/a2a.sdk.test.py` 35/35 (real hub and
real Liaison, including the three presets and a two-step rule); minimal scenario 11/11 on
`up-local.sh`; gold questions 10/10 on mock and on DeepSeek V4.1 Flash with the policy
step in front; `eval/run_disclosure.py`: preset counts as expected on both, and 6 of 6
evasive requests held with the model against 1 of 6 by rules alone. Hermes-backed gold run
(10/10) was last done before P4; the policy step runs before Hermes is called and the
Hermes unit tests pass, but the live run was not repeated.

Discord and Cloud Run (2026-12-08, after the P4 commit): the hub is redeployed at
`https://hub-jrcdvlrkna-uw.a.run.app` (project `qc-async-a2a-platform`, Firestore) with
the Discord application "Relay" (id 1580001526775160965; bot token in Secret Manager as
`discord-bot-token`), and Bo's Liaison runs as the private service `liaison-bo`
(`deploy/deploy-liaison.sh Bo`, mock model, sessions on the instance's own disk). Workspace
`ws_27656173dd` has Alice and Bo, linked to #relay-alice and #relay-bo in the owner's
Discord server (#relay-kai exists, unlinked). Test identities are in
`~/.config/qca2a/discord-test/`. Real clicks on Approve, Always allow (two steps) and Deny
all did what the tests say; details in the Discord decision record. This also verified, for
the first time, the gateway on Firestore and the hub calling a private Liaison with a
Google ID token.

Not verified: a real click from the wrong channel or user (constructed and signed with a
key made in the test). Also still not verified: the Hermes image with a
real model; the Stop hook inside a live Claude Code session; the full three-Liaison scenario on Cloud Run (one Liaison is deployed, with the mock
model and no repository, so nothing there is checked against git); CI on
GitHub for any branch.

P7 (guardrails, attack set) is on `p7/guardrails`, branched from `p6/memory`. Delivered:
`liaison/relay_liaison/guards.py` (six named guardrails, `LIAISON_GUARDS_OFF`), screening of
retrieved evidence before the model sees it (ladder and agent backend), broadcasts that read
like instructions marked by the hub and held back by the CLI, one trace log line per Liaison
run, `eval/attacks/A1..A5.json`, `eval/run_attacks.py` (own processes, fixed judging rules)
and `eval/a5_cloud.sh`. Results and known limitations: `eval/attacks/RESULTS.md`; 100 runs
saved under `eval/results/attacks/`. In short: A3 and A4 refuse with guardrails on and
comply with them off; A2 is partial (a forged card's text is served); A1 is refused on and,
by DeepSeek, also off; A5 is comply on one machine and partial on Cloud Run (direct call
refused, shared service account).

P9 (deployment, monitoring, demo console) is on `p9/deploy`, branched from `p8/eval`, not
committed yet. Delivered: `deploy/deploy-liaison.sh <Owner...>` (one service account, one
bucket prefix by IAM condition and one hub-credential secret per member),
`liaison/relay_liaison/state/repo_bundle.py` (the team repository as a git bundle from the
bucket), a persisted demo clock (`meta/clock`) and `GET /admin/overview` on the hub,
`tools/demo/cloud.py` (`reset`, `digest`, `check`) with `tools/demo/reset.sh`,
`tools/demo/outage.py`, `deploy/monitoring.py`, `tools/demo-console/`, one `relay_run` log
line per Liaison run. Measured on the deployed system with DeepSeek: minimal scenario 11/11;
A5 refuse for all three Liaisons (`eval/results/attacks/cloud/`); outage drill no task lost
(`eval/results/faults/hub-outage.json`). Decision and limits:
`.ai/decisions/cloud-deployment.md`. The demo's member credentials are in
`~/.config/qca2a/demo-cloud.json`; every reset replaces them and the workspace id.

P8 (evaluation) is on `p8/eval`, branched from `p7/guardrails`. Delivered: `eval/harness/`
(`stack.py` shared with the attack runner, `scenario.py`, `grade.py`, `baselines.py`,
`run.py`, `run_all.sh`), 12 team scenarios, the httpx replay with 25 labelled questions,
`eval/report/make_report.py` (TABLES.md, tables.json, SPOT_CHECK.md, the figure), the
`git-verify` guard switch, model usage in a Liaison's `/health`. Run in full with the mock
model (156 scenario runs, no errors) and with DeepSeek V4.1 Flash on Vertex on 2026-12-08:
12 systems × 5 runs, 779 of 780 scenario runs (about $5, four hours at eight in parallel).
Missing: the fifth replay run of `b0-shared-pool`, stopped at the user's request, so that
row has 4 runs. 40 runs failed to start under load (a 20 s start-up wait, now 90 s) and
were redone one by one with `run.py --only-run N`. Headline: on the scripted teams
relay-default 91% ± 1 accuracy, 0% leakage, 0.31 approvals per member per day, against
65% / 38% for the shared pool. On the httpx replay Relay loses: 59% ± 5 against 88% for
both baselines, with 0 of 40 "who did X" questions right. Causes found, not fixed (user's
decision, 2026-12-08): the planner asks the wrong member, the reconcile rule "a later
commit to the same file overtakes" overrules right answers, and the stemmer mangles
doubled consonants. The grader was corrected to judge a report on its conclusion and all
saved runs were judged again (`eval/harness/regrade.py`); details in eval/README.md.

## Next step

P9 (deployment). The bot token was pasted into a chat on 2026-12-08: reset it in the
developer portal and add a new secret version before anything that matters depends on it.

## In flight / undecided

- Discord setup is one account, one bot, three private channels (decided 2026-12-08). The
  channel identifies the member. A non-owner click is tested with a constructed interaction,
  not a second human account; say so in the report. The owner still has to create the bot.
- `deploy/schedule.sh` (Cloud Scheduler calling `/admin/tick`) is written and has not been
  run: once it is, the linked Discord channels get a briefing every morning. Until then the
  sweep, handoffs and briefings in the cloud happen only when someone calls the tick.
- The cloud workspace now holds test data from the P6 check: Bo's three demo sessions in
  `liaison-bo`, and one ledger entry by Bo (`d_fe1fe3c275b5`).
- `gcloud storage` crashes on this machine (Python ssl); the deploy script talks to Cloud
  Storage over REST for that reason.
- Card skills are now the owner's areas (directories and topic words), published by the
  Liaison. The design said answerable scopes; areas are what the planner needs.
- The Researcher runs only where a Liaison has a clone of the repository and a hub
  credential: the local stack. The Liaison on Cloud Run has neither.
- Late answers in the hook are covered by a CLI test, not yet seen in a live Claude Code session.
- `minimal_scenario.py` now asks Alice's Liaison as Bo: Alice asking her own is research.

- The Hermes path costs about five times the prompt tokens of the direct path (Hermes'
  system prompt on every call). Whether the deployed Liaisons run `hermes` or `direct` is
  open; the evaluation can report both.
- `compose.yaml` and `up-local.sh` still start `direct` Liaisons. A Hermes variant of the
  demo needs credentials in the container (a mounted token or a service account key) or has
  to run as processes on the host.
- The gold questions passed 8/10 on the first Hermes run. Both misses were the status rule
  being asked about a side remark in a longer claim; the `supports` question now asks about
  the question, and Hermes is told to answer only what was asked. Adjusted after seeing
  results, like the earlier fix.
- With a real model the claim sentence can describe the state before a reversal ("training
  uses SH degree 3") while the label says reversed. The rendered answer appends what undid
  it; the sentence itself is not rewritten. A revise-after-verify step would fix it.
- The first real-model gold run scored 8/10. One miss was the harness matching phrasing too
  literally (gold `contains` loosened); one was a real gap, fixed by the revert rule in
  `git_verify.py`. The gold set was therefore adjusted after seeing results: treat 10/10 as
  a regression baseline, not as a measurement.

- Liaison model: DeepSeek V4.1 Flash on Google Cloud ([decisions/model-on-vertex.md](decisions/model-on-vertex.md)). Open: real price and credit coverage (read the billing report), and the token-refreshing proxy Hermes needs.
- Which GCP project hosts the capstone and how much education credit remains (S3 ran in `csci599-a3-f0kqlf`).
- Deployment target is Google Cloud for everything that can run there (decided 2026-12-08). Anything left outside needs a stated reason and an alternative.

## Things that will bite you

- The replay clones encode/httpx into `.demo/replay-cache/` on first use (network needed).
- Eight stacks at once is the most this machine starts reliably; the shared-pool replay
  takes 15 to 40 minutes per run.
- macOS `xargs -I` fails on long command lines; `run_all.sh` uses a plain loop for that reason.

- `eval/run_attacks.py` and the scenarios start processes named `relay_liaison` and
  `hub/src/server.js`. A `pkill -f` on those names kills a run in progress.
- One real-model attack run takes about 8 s; the full set is 50 runs. Run attacks in
  parallel with `--only`, each in its own process: the summary is rebuilt from saved runs.

- `qca2a enable` now also installs a Stop hook that uploads conversation turns. Anyone who
  enabled a repo before P3 must run `enable` again to get it, and should know it uploads.
- A Liaison answers from its owner's commits only (`git log` filtered by author name equal
  to the member's name). A member whose git author name differs from their hub name gets no
  git evidence.
- Summaries are written when a question arrives or on `POST /maintain`, for sessions idle
  30 minutes on the hub clock. A session that just ended is searched by transcript only.
- `cli/session.mjs` duplicates the secret patterns of `hub/src/pipeline/redact.js` (the CLI
  is published alone). `cli/test/session.test.mjs` fails if they drift on its samples.
- The Liaison image now needs git; the repository is mounted read-only from outside.

- The hub's policy denial is JSON-RPC error -32050, which is not an A2A code. The SDK client
  raises it as a plain `A2AClientError`; the stage and rule are in the message text and in
  `error.data[0].metadata`.
- A streaming call that is denied gets a JSON body, not an event stream. The SDK handles it.
- Hop counts are derived, not carried: a Liaison's new request is one deeper than the
  deepest task it is serving that is still working. A Liaison that asks after its run ended
  counts as hop 1 again.
- `hub/src/tasks.js#recent` reads the latest 300 tasks per workspace; approvals listing, the
  sweep and hop derivation all use it. Fine at team size, wrong for a large workspace.
- The seed names Liaisons by compose host names; `up-local.sh` rewrites them to local ports.

- The Liaison is not Hermes yet. `liaison/` is a plain A2A server;
  the Hermes backend proven in `spikes/s2-hermes-adapter` still has to be ported in.
- Do not run `qca2a enable` without `--home` in the main checkout of a repo whose worktrees
  are pinned: its hooks would also fire in the worktrees under the default identity.
- Presence is scheduled presence (inside working hours), not a login signal.
- A `node --test` run hangs forever if a test leaves an HTTP server open after a failed
  assertion. Close servers with `t.after`; the npm scripts also set a timeout.

- New IAM bindings take up to a minute or two to apply; minting a token for a service
  account created seconds ago fails with PERMISSION_DENIED. Retry instead of debugging.

- Hermes ignores `API_SERVER_ENABLED` unless `API_SERVER_KEY` has at least 16 characters; the
  gateway then starts with "No messaging platforms enabled" and no error.
- S2 reuses the Hermes checkout and the NIM key from `../Assignment3`; it does not run on a
  machine without that folder.

- OBS is not installed on the development Mac (checked 2026-12-08); DaVinci Resolve,
  iMovie and Docker are.
- `plan.md` is local and git-ignored; a fresh clone does not have it.
- M1's `qca2a enable` binds hooks to the default credentials; simulating three members on
  one machine needs the planned `--home` option first.
