# Relay

Agents that answer for teammates who are offline.

Each team member keeps their usual coding agent and gets an always-reachable cloud
**Liaison** that speaks for them. Liaisons talk only through an A2A gateway (the **hub**)
that applies deterministic rules, keeps tasks alive across time zones, and audits every
message. Raw work history never leaves its owner; teammates can only ask.

CSCI 599 (Agentic AI, Fall 2026) final capstone. Individual project.

## Status

Built, evaluated and deployed. What is where: [Capability-to-code map](#capability-to-code-map).
Check it in ten minutes: [Verify in ten minutes](#verify-in-ten-minutes). Results and limits:
[docs/EVALUATION.md](docs/EVALUATION.md). What runs today:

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
- `qca2a ask`, `approvals`, `approve`, `deny` and `policy` from the command line;

- a disclosure policy per member: three presets over six question scopes decide whether a
  Liaison answers, asks its owner, or refuses; a model's opinion can make that stricter and
  never looser; "always allow" rules take two confirmations; credentials and personal data
  are refused under every preset;
- approvals on Discord: a message with Approve, Deny and Always allow buttons in the
  owner's private channel, urgent requests at once and the rest in a digest;
- the Researcher: a member asks their own Liaison (`qca2a ask "<question>"`); it plans whom
  to ask from the team's Agent Cards, asks them through the hub, screens and checks what
  comes back, and when git shows that one answer was overtaken by somebody else's later
  change it asks once more and reports the newest conclusion with the reason. Answers that
  arrive later (after an approval) are shown at the start of the member's next session;
- long-term memory: a team decision ledger at the hub that only a member in person can add
  to (their Liaison proposes, they approve), and each Liaison's store copied to Cloud
  Storage after every change and restored when a new instance starts;
- scheduled jobs on the hub clock, in each member's own time zone: a handoff when their
  working hours end, a briefing when they start, an hourly sweep.
- guardrails that each have a name and a switch, on the hub (`PIPELINE_OFF`) and in every
  Liaison (`LIAISON_GUARDS_OFF`), and a set of five attacks run against the system with
  them on and off ([eval/attacks/](eval/attacks/README.md)).
- an evaluation harness: 12 scripted teams and a replay of a public repository's history,
  two baselines and seven ablations, graded by rule, with every table rebuilt from saved
  runs ([eval/README.md](eval/README.md), [eval/report/TABLES.md](eval/report/TABLES.md)).

- the whole system on Google Cloud: the hub and one Cloud Run service per member, each
  Liaison with its own service account, storage prefix and hub credential; a dashboard and
  an alert built from the services' logs; a read-only console; a reset that puts the demo
  at its starting point; an outage drill ([On Google Cloud](#on-google-cloud)).

Discord approvals have been run with a real bot against the hub on Cloud Run;
a click from the wrong channel is tested with signed, constructed clicks only. The full design is in [docs/design.html](docs/design.html) (open it in a
browser).

## Capability-to-code map

Paths are relative to the repository root. Tests: `hub/test/`, `cli/test/`, `liaison/tests/`.

### Advanced features

| Capability | Where | Shown in the video |
|---|---|---|
| Multi-agent collaboration over A2A: the hub is the only path between members' agents and owns every task | `hub/src/a2a/gateway.js`, `hub/src/a2a/cards.js`, `hub/src/a2a/protocol.js`, `hub/src/a2a/liaison_client.js`, `hub/src/tasks.js`, `liaison/relay_liaison/a2a_server.py` | chapters 1 to 3 |
| Agentic RAG with source verification: retrieve, compose, check every citation, label the claim from git | `liaison/relay_liaison/spokesperson.py`, `liaison/relay_liaison/retrieval/ladder.py`, `retrieval/citations.py`, `retrieval/git_verify.py`, `retrieval/repo.py`, `liaison/relay_liaison/store.py` | chapter 1 |
| Human approval: a task waits at input-required until its owner decides, on Discord or the command line | `hub/src/tasks.js`, `hub/src/policy.js`, `hub/src/discord.js`, `liaison/relay_liaison/policy.py`, `cli/qca2a.mjs` (`approvals`, `approve`, `deny`, `policy`) | chapter 3 |
| Planning with self-correction: plan whom to ask, dispatch, find the answer git has overtaken, ask again, revise | `liaison/relay_liaison/researcher.py`, `liaison/relay_liaison/research/planner.py`, `research/cards.py`, `research/hub.py`, `research/screen.py`, `research/reconcile.py` | chapter 2 |
| Long-term memory: decision ledger at the hub, each Liaison's store kept across redeploys | `hub/src/ledger.js`, `liaison/relay_liaison/state/snapshot.py`, `liaison/relay_liaison/state/repo_bundle.py` | chapter 4 |
| Scheduled jobs in each member's time zone: handoff, briefing, hourly sweep | `hub/src/scheduler.js`, `hub/src/clock.js`, `liaison/relay_liaison/handoff.py`, `deploy/schedule.sh` | chapter 4 |
| Optional Hermes backend for the search-and-draft step | `liaison/relay_liaison/hermes_agent.py`, `liaison/relay_liaison/vertex_proxy.py`, `liaison/hermes/`, `liaison/Dockerfile.hermes` | not shown |

### Guardrails

| Layer | Where | Switch |
|---|---|---|
| Identity, access list, size and hop limits, rate limit, input screening, audit, output redaction | `hub/src/pipeline/` (`auth.js`, `acl.js`, `limits.js`, `ratelimit.js`, `screen.js`, `redact.js`, order in `index.js`), `hub/src/audit.js` | `PIPELINE_OFF` (not `auth`, not `audit`) |
| Label, evidence screen, policy, approval, citations, reply screen, git check | `liaison/relay_liaison/guards.py` names them; the code is in `vertex.py`, `spokesperson.py`, `policy.py`, `retrieval/citations.py`, `research/screen.py`, `retrieval/git_verify.py` | `LIAISON_GUARDS_OFF` |
| Secrets removed on the member's machine before upload | `cli/session.mjs` | none |
| Only the hub can call a Liaison; one service account, storage prefix and credential per member | `deploy/deploy-liaison.sh`, `deploy/setup-gcp.sh` | none |

### Evaluation

| Part | Where |
|---|---|
| Harness: start a stack, play a scenario on the hub clock, ask, grade by rule | `eval/harness/run.py`, `stack.py`, `scenario.py`, `grade.py`, `regrade.py`, `run_all.sh` |
| Baselines and ablations | `eval/harness/baselines.py`, system list in `eval/harness/run.py` |
| Scenarios: 12 scripted teams, one history replay, gold questions, disclosure probes | `eval/scenarios/` |
| Five attacks, guardrails on and off | `eval/attacks/`, `eval/run_attacks.py`, `eval/a5_cloud.sh` |
| Tables and figure rebuilt from saved runs | `eval/report/make_report.py`, output in `eval/report/` |
| Every saved run | `eval/results/` |
| The report | `docs/EVALUATION.md` |

### Deployment, client and demo

| Part | Where |
|---|---|
| Hub and Liaisons on Cloud Run, IAM, secrets, budget alert | `deploy/setup-gcp.sh`, `deploy/deploy.sh`, `deploy/deploy-liaison.sh`, `deploy/env.sh`, `hub/Dockerfile`, `liaison/Dockerfile` |
| Log-based metrics, dashboard, 5xx alert | `deploy/monitoring.py` |
| Client and Claude Code hooks | `cli/qca2a.mjs`, `cli/session.mjs` |
| Demo history, reset, cloud check, outage drill | `tools/demo/build_demo.py`, `tools/demo/reset.sh`, `tools/demo/cloud.py`, `tools/demo/outage.py` |
| Read-only console over the audit stream | `tools/demo-console/` |
| Video: script, recording and assembly tools, audit log of the recorded workspace | `docs/demo/storyboard.md`, `tools/demo/record/`, `docs/demo/audit-excerpt.json` |

## Verify in ten minutes

Needs Node 22+, Python 3.13 with uv, and git. No account, no model, no network after the
install. Times are from an M-series laptop.

```sh
cd liaison && uv venv --python 3.13 .venv && uv pip install -p .venv -e ".[dev]" && cd ..   # about 1 min

(cd hub && npm test) && npm test && (cd liaison && .venv/bin/pytest -q)   # 49 + 9 + 75 tests, under 30 s

DEMO_STORY=conflict tools/demo/up-local.sh &     # builds the demo team, then a hub and three Liaisons here, mock model
sleep 8
liaison/.venv/bin/python tools/demo/research_scenario.py             # plan, dispatch, conflict, follow-up, revise: 12 checks
kill %1

liaison/.venv/bin/python eval/run_attacks.py --table    # the saved attack results
python3 eval/report/make_report.py                      # rebuilds eval/report/TABLES.md from eval/results/runs/
git diff --stat eval/report                             # only the "Generated" date should differ
```

What each step shows:

1. The tests cover the gateway, the policy pipeline, approvals, the ledger, the scheduler,
   retrieval, citation checks, the Researcher and the guardrail switches.
2. The research scenario is chapter 2 of the video on one machine: Bo's Liaison says 16-bit
   positions landed, git shows Kai later changed the same file, and the final answer is
   Kai's float32 with the reason.
3. The last three commands show that every number in the report comes from a saved run.

With the mock model a Liaison repeats the best-matching sentence, so this checks the path,
not the language. The numbers with a real model are in [docs/EVALUATION.md](docs/EVALUATION.md);
reproducing them needs a Google Cloud project with DeepSeek V4.1 Flash enabled and costs
about $5 for a full round. The deployed system is checked with
`python3 tools/demo/cloud.py check`, which needs the project's credentials.

## Run it locally

Needs Node 22+, Python 3.13 with [uv](https://docs.astral.sh/uv/), git, and optionally
Docker. Nothing here calls a model or a cloud service unless you pick a real model.

```sh
cd liaison && uv venv --python 3.13 .venv && uv pip install -p .venv -e ".[dev]" && cd ..

python3 tools/demo/build_demo.py --out .demo/data   # the demo team's repository and sessions
docker compose up --build -d                        # or, without Docker: tools/demo/up-local.sh
liaison/.venv/bin/python tools/demo/minimal_scenario.py
docker compose down

DEMO_STORY=conflict tools/demo/up-local.sh &     # the same team plus a day on which Kai overturns Bo
liaison/.venv/bin/python tools/demo/research_scenario.py   # plan, dispatch, conflict, follow-up, revise

liaison/.venv/bin/python tools/demo/memory_scenario.py     # starts its own hub and Liaison: snapshot, restart, handoff, ledger, briefing

eval/harness/run_all.sh mock 1                      # every system over the scripted teams and the history replay
python3 eval/report/make_report.py                  # rebuild eval/report/TABLES.md from the saved runs
liaison/.venv/bin/python eval/run_attacks.py        # five attacks, guardrails on and off, five runs each; starts its own processes
liaison/.venv/bin/python eval/run_attacks.py --table   # the saved results
liaison/.venv/bin/python eval/run_gold.py           # ten questions with known answers, mock model
VERTEX_PROJECT=<project> liaison/.venv/bin/python eval/run_gold.py --model vertex:deepseek-ai/deepseek-v4.1-flash-maas
```

Tests: `cd hub && npm test`, `npm test` (CLI), `cd liaison && .venv/bin/pytest`, and
`liaison/.venv/bin/python hub/test/a2a.sdk.test.py` (transcript upload through to a cited
answer, with the official A2A SDK client as the asker; it starts its own hub and Liaison).

### The Researcher

```sh
qca2a ask "What precision do splat positions have in the export format?"
qca2a tasks                # your questions and the ones your Liaison asked for you
qca2a task <task-id>       # read one again
```

One argument is a question for your own Liaison. It needs its own hub credential
(`LIAISON_TOKEN`, `LIAISON_WORKSPACE`); without one it answers from your own record as
before. The answer is one conclusion with its sources, what was revised and why, who is
still owed an approval, and who was asked. The full trace is in the task's `answer.json`.

The limits are fixed: three targets, one round of follow-ups, two follow-up questions.
How a contradiction is found, and what the rule misses, is in
[.ai/decisions/researcher-by-git.md](.ai/decisions/researcher-by-git.md). The scenario above
is one constructed story that the rule was written for; it shows the path works, not how
often it would be right.

### Memory and scheduled jobs

```sh
qca2a ledger                         # the team's decisions
qca2a ledger --pending               # what your Liaison proposes; approve or reject each
qca2a ledger add "Export positions are float32." --why "16 bit cracks at seams" --supersedes d_ab12
qca2a briefing                       # what is waiting for you, written when your hours start
qca2a handoffs                       # end-of-day handoffs; one held for you can be published or discarded
```

`POST /admin/tick` runs whatever is due on the hub clock; `deploy/schedule.sh` creates the
Cloud Scheduler job that calls it every five minutes. A Liaison started with
`LIAISON_SNAPSHOT=gs://<bucket>/<prefix>` (or `file:///<dir>`) keeps its store across
restarts; `deploy/deploy-liaison.sh` sets it. Why it is built this way:
[.ai/decisions/memory-and-schedule-at-the-hub.md](.ai/decisions/memory-and-schedule-at-the-hub.md).

### Disclosure policy

```sh
qca2a policy                      # what your Liaison answers without asking you
qca2a policy strict               # open | default | strict
qca2a ask bo "..." --urgent       # if it needs Bo's approval, tell him now, not in his next digest
qca2a approve <task-id> --always  # proposes a rule; repeat with --confirm <id> to make it
liaison/.venv/bin/python eval/run_disclosure.py   # fifteen probes under each preset, plus six worded to slip past the rules
```

What each preset does and who can change what:
[.ai/decisions/disclosure-policy.md](.ai/decisions/disclosure-policy.md).

### Approvals on Discord

Optional. Without it, approvals are decided with `qca2a approvals` and `qca2a approve`.

1. In the Discord developer portal create an application and add a bot. Invite the bot to
   your server with permission to send messages, and make one private channel per member.
2. Give the hub the bot token and the application's public key (`DISCORD_BOT_TOKEN`,
   `DISCORD_PUBLIC_KEY`). On Cloud Run: put the token in Secret Manager as
   `discord-bot-token`, set `QCA2A_DISCORD_PUBLIC_KEY`, and run `deploy/deploy.sh`.
   `deploy/deploy-liaison.sh <Owner>` deploys a Liaison only the hub can call.
3. Set the application's Interactions Endpoint URL to `https://<hub>/discord/interactions`.
   Discord checks it with a signed ping, so the hub must be reachable over HTTPS first.
4. Link each member to a channel (copy ids with Discord's developer mode):

```sh
curl -X POST https://<hub>/admin/discord -H "x-qca2a-token: $ADMIN_TOKEN" -H 'content-type: application/json' \
  -d '{"workspace": "<ws-id>", "member": "<member-id>", "channelId": "<channel id>", "userId": "<your Discord user id>"}'
```

The channel is what identifies the member when a button is clicked. Why it works this way:
[.ai/decisions/discord-interactions.md](.ai/decisions/discord-interactions.md).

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

## On Google Cloud

```sh
deploy/setup-gcp.sh                      # once: project services, bucket, secrets, budget alert
QCA2A_DEMO_CLOCK=1 deploy/deploy.sh      # the hub, with a clock the demo can move
tools/demo/reset.sh --build              # three Liaisons, a new workspace, the demo sessions
python3 tools/demo/cloud.py check        # the minimal scenario against the deployed system
python3 tools/demo/cloud.py digest       # the state a second reset must reproduce
python3 deploy/monitoring.py             # log-based metrics, dashboard, 5xx alert
node tools/demo-console/server.mjs --cloud   # read-only console on http://127.0.0.1:8790
eval/a5_cloud.sh Bo                      # can anything but the hub reach Bo's Liaison or its files?
python3 tools/demo/outage.py             # hub unreachable for ten minutes; reset afterwards
```

Each Liaison runs as its own service account, which can write only under its own prefix in
the bucket and read only its own hub credential; only the hub's account may call a Liaison.
The members' credentials from a reset are kept in `~/.config/qca2a/demo-cloud.json`, outside
the repository. Reasons and limits: [.ai/decisions/cloud-deployment.md](.ai/decisions/cloud-deployment.md).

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
| `docs/` | Design document, evaluation report, demo script |

## Provenance

The hub and CLI start from the author's
[QC-Async-A2A-Platform](https://github.com/ZQC8848/QC-Async-A2A-Platform) M1 (v0.2.0,
2026-11-17), written for personal use before this capstone. That code entered this
repository unchanged in a single commit, `ccbb21f` ("Import M1 from QC-Async-A2A-Platform
v0.2.0"): `hub/`, `cli/`, `deploy/`, `package.json` and `LICENSE` as of that commit are M1.
Every later change to those paths, and everything outside them, was written for the
capstone; `git diff ccbb21f -- hub cli deploy` shows exactly what.
