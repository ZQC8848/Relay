# Current state

**Last updated: 2026-12-08**

> This file expires. Update it at the end of a working session.

## Where things stand

P0 (spikes), P1 (skeleton) and P2 (hub A2A gateway) are done. P1 is merged to `main`; P2 is
on branch `p2/gateway`, not yet committed.

P2 delivered: the hub is the A2A server callers talk to
([decisions/hub-owns-tasks.md](decisions/hub-owns-tasks.md)). `hub/src/a2a/` holds the
JSON-RPC gateway (`SendMessage`, `SendStreamingMessage`, `GetTask`, `CancelTask`), Agent
Cards and the client the hub uses to call a Liaison; `hub/src/tasks.js` the task store and
state machine; `hub/src/pipeline/` one file per policy stage (auth, acl, limits, ratelimit,
screen, then audit, route, redact), five of them switchable with `PIPELINE_OFF`;
`hub/src/audit.js` the audit stream (`GET /admin/audit`). A Liaison has its own credential
(`qcl.…`), registered by the admin (`POST /admin/liaisons`). Approvals are held by the hub
and decided only with a member's own credential (`/ws/:id/approvals`); `POST /admin/sweep`
expires them and retries Liaisons that were down. The Liaison stub asks for approval before
sharing a raw transcript or anything under `private/`.

Verified: hub 27 tests, CLI 1, Liaison 6; `hub/test/a2a.sdk.test.py` 18/18 (official SDK
client against a real hub and Liaison); `tools/demo/minimal_scenario.py` 11/11 on both
docker compose and `tools/demo/up-local.sh`.

Not verified: the gateway on Firestore (every P2 test uses the memory store); the hub
calling a Liaison on Cloud Run with a Google ID token (`LIAISON_AUTH=google-id-token` is
written from the S3 result but has not run); CI on GitHub for this branch; live Claude Code
sessions in the three worktrees.

## Next step

P3 (session capture and retrieval), then P4 (disclosure policy and the Discord approval
handler, which calls the approvals API with the member's credential).

## In flight / undecided

- Discord setup is one account, one bot, three private channels (decided 2026-12-08). The
  channel identifies the member. A non-owner click is tested with a constructed interaction,
  not a second human account; say so in the report. The owner still has to create the bot.

- Nothing calls `POST /admin/sweep` on a schedule yet; Cloud Scheduler does at deployment.
  Until then approvals expire only when someone tries to decide them or the sweep is run by hand.
- The CLI has no `ask`, `approvals` or `approve` command yet; the gateway is reachable by
  A2A clients and curl only.

- Liaison model: DeepSeek V4.1 Flash on Google Cloud ([decisions/model-on-vertex.md](decisions/model-on-vertex.md)). Open: real price and credit coverage (read the billing report), and the token-refreshing proxy Hermes needs.
- Which GCP project hosts the capstone and how much education credit remains (S3 ran in `csci599-a3-f0kqlf`).
- Deployment target is Google Cloud for everything that can run there (decided 2026-12-08). Anything left outside needs a stated reason and an alternative.

## Things that will bite you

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
