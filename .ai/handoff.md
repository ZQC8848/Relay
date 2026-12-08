# Current state

**Last updated: 2026-12-08**

> This file expires. Update it at the end of a working session.

## Where things stand

P0 (spikes) and P1 (skeleton) are done; P1 is on branch `p1/skeleton`, built on `main`
after `spike/p0` was merged. See [decisions/hub-relayed-a2a.md](decisions/hub-relayed-a2a.md)
for what the spikes established.

P1 delivered: M1 imported as its own commit (`ccbb21f`); a hub clock that demo mode can
move (`hub/src/clock.js`, `POST /admin/clock` behind `DEMO_CLOCK=1`) with scheduled presence
per time zone; memory-only seeding; `qca2a enable --home`; a Liaison skeleton
(`liaison/relay_liaison/`) on the A2A SDK with a mock model; `compose.yaml`,
`tools/demo/` and CI.

Verified: hub 11 tests, CLI 1, Liaison 4; `tools/demo/minimal_scenario.py` 10/10 on both
docker compose and `tools/demo/up-local.sh`.

Not verified: live Claude Code sessions in the three worktrees. The hook was exercised by
feeding it the hook JSON on stdin, which is what Claude Code does, but nobody opened a
session there. CI has not run on GitHub yet.

## Next step

P2 (hub A2A gateway) and P3 (session capture and retrieval) are independent. Before P2's
task store: settle how long approvals are held (below) and write it into the design.

## In flight / undecided

- Discord setup is one account, one bot, three private channels (decided 2026-12-08). The
  channel identifies the member. A non-owner click is tested with a constructed interaction,
  not a second human account; say so in the report. The owner still has to create the bot.

- Long approvals: Hermes parks a run for `approvals.timeout` seconds only. Proposed: the hub
  holds the task at input-required and starts a new Liaison run with the grant when the
  owner answers. Not yet written into the design document.

- Liaison model: DeepSeek V4.1 Flash on Google Cloud ([decisions/model-on-vertex.md](decisions/model-on-vertex.md)). Open: real price and credit coverage (read the billing report), and the token-refreshing proxy Hermes needs.
- Which GCP project hosts the capstone and how much education credit remains (S3 ran in `csci599-a3-f0kqlf`).
- Deployment target is Google Cloud for everything that can run there (decided 2026-12-08). Anything left outside needs a stated reason and an alternative.

## Things that will bite you

- The Liaison is not Hermes yet. `liaison/` is a plain A2A server with word-overlap search;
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
