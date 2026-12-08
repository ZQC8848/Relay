# Relay

Agents that answer for teammates who are offline.

Each team member keeps their usual coding agent and gets an always-reachable cloud
**Liaison** that speaks for them. Liaisons talk only through an A2A gateway (the **hub**)
that applies deterministic rules, keeps tasks alive across time zones, and audits every
message. Raw work history never leaves its owner; teammates can only ask.

CSCI 599 (Agentic AI, Fall 2026) final capstone. Individual project.

## Status

Spokesperson stage (P3). What runs today:

- the hub from M1 (workspaces, members, broadcasts) plus a clock that tests and demos can
  move, and scheduled presence per member time zone;
- the hub as an A2A v1.0 gateway: it serves each member's Agent Card, owns every task,
  runs a policy pipeline on each message (identity, access list, size and hop limits, rate
  limit, input screening, audit, output redaction) and calls the member's Liaison;
- approvals held by the hub: a task that needs its owner's consent waits at input-required
  until the owner decides in person, for hours if need be;
- session capture: a Claude Code hook uploads each finished turn to the member's own
  Liaison, with secrets removed on the member's machine first;
- the Spokesperson: a Liaison answers questions about its owner's work from session
  summaries, transcripts and git, cites the turns and commits it relies on, has every
  citation checked, and labels the claim landed, discussed only or reversed by what git
  and later sessions show;
- an optional Hermes backend: a [Hermes](https://github.com/NousResearch/hermes-agent)
  agent with exactly one tool does the searching and writes the draft, and the same
  checks run on what it returns;
- `qca2a ask`, `approvals`, `approve` and `deny` from the command line.

Not built yet: the full disclosure policy and the
Discord approval flow, planning, memory, the evaluation harness beyond ten gold questions,
cloud deployment. The full design is in [docs/design.html](docs/design.html) (open it in a
browser).

## Run it locally

Needs Node 22+, Python 3.13 with [uv](https://docs.astral.sh/uv/), git, and optionally
Docker. Nothing here calls a model or a cloud service unless you pick a real model.

```sh
cd liaison && uv venv --python 3.13 .venv && uv pip install -p .venv -e ".[dev]" && cd ..

python3 tools/demo/build_demo.py --out .demo/data   # the demo team's repository and sessions
docker compose up --build -d                        # or, without Docker: tools/demo/up-local.sh
liaison/.venv/bin/python tools/demo/minimal_scenario.py
docker compose down

liaison/.venv/bin/python eval/run_gold.py           # ten questions with known answers, mock model
VERTEX_PROJECT=<project> liaison/.venv/bin/python eval/run_gold.py --model vertex:deepseek-ai/deepseek-v4.1-flash-maas
```

Tests: `cd hub && npm test`, `npm test` (CLI), `cd liaison && .venv/bin/pytest`, and
`liaison/.venv/bin/python hub/test/a2a.sdk.test.py` (transcript upload through to a cited
answer, with the official A2A SDK client as the asker; it starts its own hub and Liaison).

### The Liaison on Hermes

By default a Liaison calls the model itself (`LIAISON_BACKEND=direct`). With
`LIAISON_BACKEND=hermes` a Hermes agent decides what to search and writes the draft; the
citation check, the status rule and approvals are the same. Why it is split this way:
[.ai/decisions/hermes-does-research.md](.ai/decisions/hermes-does-research.md).

It needs Hermes v0.22.7 (set `HERMES_BIN` to its executable) and a Google Cloud project
with the model enabled (`gcloud auth login` locally; the service account on Cloud Run).

```sh
# the ten gold questions, answered through Hermes
VERTEX_PROJECT=<project> HERMES_BIN=<path>/hermes liaison/.venv/bin/python eval/run_gold.py \
  --backend hermes --model vertex:deepseek-ai/deepseek-v4.1-flash-maas

# one Liaison with its Hermes beside it (also needs the LIAISON_* variables and HUB_URL)
VERTEX_PROJECT=<project> HERMES_BIN=<path>/hermes liaison/hermes/start.sh --with-liaison

# the same as a container image (1.1 GB; installs Hermes from its pinned tag)
docker build -f liaison/Dockerfile.hermes -t relay-liaison-hermes liaison
```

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
