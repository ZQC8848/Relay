# Relay

Agents that answer for teammates who are offline.

Each team member keeps their usual coding agent and gets an always-reachable cloud
**Liaison** that speaks for them. Liaisons talk only through an A2A gateway (the **hub**)
that applies deterministic rules, keeps tasks alive across time zones, and audits every
message. Raw work history never leaves its owner; teammates can only ask.

CSCI 599 (Agentic AI, Fall 2026) final capstone. Individual project.

## Status

Gateway stage (P2). What runs today:

- the hub from M1 (workspaces, members, broadcasts) plus a clock that tests and demos can
  move, and scheduled presence per member time zone;
- the hub as an A2A v1.0 gateway: it serves each member's Agent Card, owns every task,
  runs a policy pipeline on each message (identity, access list, size and hop limits, rate
  limit, input screening, audit, output redaction) and calls the member's Liaison;
- approvals held by the hub: a task that needs its owner's consent waits at input-required
  until the owner decides in person, for hours if need be;
- a Liaison skeleton: an A2A v1.0 agent on the official SDK that answers from its owner's
  notes with a deterministic mock model;
- `qca2a enable --home`, which pins a git worktree to one identity so three members can be
  simulated on one machine.

Not built yet: session capture, retrieval with git verification, the real disclosure
policy and the Discord approval flow, planning, memory, evaluation, cloud deployment. The
full design is in [docs/design.html](docs/design.html) (open it in a browser).

## Run it locally

Needs Node 22+, Python 3.13 with [uv](https://docs.astral.sh/uv/), and optionally Docker.
Nothing here calls a model or a cloud service.

```sh
cd liaison && uv venv --python 3.13 .venv && uv pip install -p .venv -e ".[dev]" && cd ..

docker compose up --build -d          # or, without Docker: tools/demo/up-local.sh
liaison/.venv/bin/python tools/demo/minimal_scenario.py
tools/demo/setup-worktrees.sh         # three members as three worktrees under .demo/
docker compose down
```

Tests: `cd hub && npm test`, `npm test` (CLI), `cd liaison && .venv/bin/pytest`, and
`liaison/.venv/bin/python hub/test/a2a.sdk.test.py` (the gateway driven by the official
A2A SDK client; it starts its own hub and Liaison).

## Layout

| Path | What |
|---|---|
| `hub/` | A2A gateway on Cloud Run: identities, Agent Cards, ACL, tasks, decision ledger, audit, policy pipeline |
| `liaison/` | Per-member Hermes agent: A2A server, retrieval with git verification, approvals, research planner, state snapshots, cron |
| `cli/` | `qca2a` client and Claude Code hooks |
| `spikes/` | Throwaway code that tested the design's assumptions before the build |
| `eval/` | Scenario harness, baselines, attacks, report generation |
| `deploy/` | Cloud Run, IAM and monitoring setup |
| `tools/` | Demo console, demo reset and seeding |
| `docs/` | Design document |

## Provenance

The hub and CLI start from the author's
[QC-Async-A2A-Platform](https://github.com/ZQC8848/QC-Async-A2A-Platform) M1 (v0.2.0,
2026-11-17), written for personal use before this capstone. That code entered this
repository unchanged in a single commit, `ccbb21f` ("Import M1 from QC-Async-A2A-Platform
v0.2.0"): `hub/`, `cli/`, `deploy/`, `package.json` and `LICENSE` as of that commit are M1.
Every later change to those paths, and everything outside them, was written for the
capstone; `git diff ccbb21f -- hub cli deploy` shows exactly what.
