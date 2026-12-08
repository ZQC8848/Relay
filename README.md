# Relay

Agents that answer for teammates who are offline.

Each team member keeps their usual coding agent and gets an always-reachable cloud
**Liaison** that speaks for them. Liaisons talk only through an A2A gateway (the **hub**)
that applies deterministic rules, keeps tasks alive across time zones, and audits every
message. Raw work history never leaves its owner; teammates can only ask.

CSCI 599 (Agentic AI, Fall 2026) final capstone. Individual project.

## Status

Design stage. No capstone code yet. The full design is in
[docs/design.html](docs/design.html) (open it in a browser): architecture, requirement
compliance, advanced features, safety subsystem, evaluation plan, deployment,
capability-to-code map, and the single-machine simulation and recording plan.

## Planned layout

| Path | What |
|---|---|
| `hub/` | A2A gateway on Cloud Run: identities, Agent Cards, ACL, tasks, decision ledger, audit, policy pipeline |
| `liaison/` | Per-member Hermes agent: A2A server, retrieval with git verification, approvals, research planner, state snapshots, cron |
| `cli/` | `qca2a` client and Claude Code hooks |
| `eval/` | Scenario harness, baselines, attacks, report generation |
| `deploy/` | Cloud Run, IAM and monitoring setup |
| `tools/` | Demo console, demo reset and seeding |
| `docs/` | Design document |

## Provenance

The hub and CLI will start from the author's
[QC-Async-A2A-Platform](https://github.com/ZQC8848/QC-Async-A2A-Platform) M1 (v0.2.0,
2026-11-17), written for personal use before this capstone. Code carried over from M1 and
code written for the capstone will be marked separately here.
