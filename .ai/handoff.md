# Current state

**Last updated: 2026-12-08**

> This file expires. Update it at the end of a working session.

## Where things stand

Design is complete ([docs/design.html](../docs/design.html), checked against Syllabus v27
and Lecture 27). Branch `spike/p0` holds the three P0 spikes under `spikes/`; nothing else
is built and M1 code has not been copied in.

| Spike | Result |
|---|---|
| S1 relay conformance | Passed 11/11 (`spikes/s1-a2a-relay/run.sh`) |
| S2 Hermes adapter with pause and resume | Passed 5/5 (`spikes/s2-hermes-adapter/run.sh`), with the approval-timeout limit below |
| S3 Cloud Run Instance invoker restriction | Passed 3/3 with a project-level grant; an Instance-level grant is not honored (`spikes/s3-cloud-run-invoker/run.sh`) |

Details and consequences are in [decisions/hub-relayed-a2a.md](decisions/hub-relayed-a2a.md).

## Next step

P0 is done. Decide how long approvals are held (see below), fold that into the design
document, then start P1.

## In flight / undecided

- Discord setup is one account, one bot, three private channels (decided 2026-12-08). The
  channel identifies the member. A non-owner click is tested with a constructed interaction,
  not a second human account; say so in the report. The owner still has to create the bot.

- Long approvals: Hermes parks a run for `approvals.timeout` seconds only. Proposed: the hub
  holds the task at input-required and starts a new Liaison run with the grant when the
  owner answers. Not yet written into the design document.

- Liaison model is DeepSeek (decided 2026-12-08). Open: through NIM (`deepseek-ai/deepseek-v4.1-flash`, existing A3 key) or DeepSeek's own API (new key).
- Which GCP project hosts the capstone and how much education credit remains (S3 ran in `csci599-a3-f0kqlf`).
- Piazza: local versus Google Cloud for the final project.
- Assignment 4 due date is not in the syllabus or Lecture 27.

## Things that will bite you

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
