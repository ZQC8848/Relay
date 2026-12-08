# Current state

**Last updated: 2026-12-08**

> This file expires. Update it at the end of a working session.

## Where things stand

P0 (spikes), P1 (skeleton) and P2 (hub A2A gateway) are done and pushed; P2 is on
`p2/gateway` (commit `3434330`, no pull request yet). P3 (Spokesperson) is on
`p3/spokesperson`, branched from `p2/gateway`, not yet committed.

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

Verified: hub 28 tests, CLI 6, Liaison 14; `hub/test/a2a.sdk.test.py` 25/25 (transcript
upload through to a cited answer, SDK client as the asker); minimal scenario 11/11 on
docker compose and `up-local.sh`; gold questions 10/10 on the mock model and 10/10 on
DeepSeek V4.1 Flash through Vertex AI (43 calls, about 11k tokens).

Not verified: the Stop hook inside a live Claude Code session (it is driven with the hook
JSON on stdin and with generated transcripts; real transcripts were only inspected for
shape); anything on Firestore or Cloud Run; CI on GitHub for either branch.

Not done in P3: the Hermes backend. The Liaison is still a plain A2A server that calls the
model directly through `relay_liaison/model.py`. The plan's row "hand the task to Hermes"
is open; decide whether Hermes wraps the Spokesperson or the four model jobs become its tools.

## Next step

P4 (disclosure policy, Discord approvals), or the Hermes port first if the Liaison is to be
Hermes before more is built on it.

## In flight / undecided

- Discord setup is one account, one bot, three private channels (decided 2026-12-08). The
  channel identifies the member. A non-owner click is tested with a constructed interaction,
  not a second human account; say so in the report. The owner still has to create the bot.

- Nothing calls `POST /admin/sweep` on a schedule yet; Cloud Scheduler does at deployment.
  Until then approvals expire only when someone tries to decide them or the sweep is run by hand.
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
