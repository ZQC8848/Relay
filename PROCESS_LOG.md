# Process Log

December 8–9, 2026

I developed Relay with substantial AI assistance. I set the project scope and architectural constraints; Claude generated implementation code, tests, evaluation scripts, deployment tooling, and documentation drafts. Work proceeded through staged requests covering feasibility spikes, the A2A gateway, session retrieval, disclosure approvals, research, memory, guardrails, and evaluation. Decisions and verification results were recorded in [decision records](.ai/decisions/) and the handoff log. My existing M1 hub and CLI were imported separately in commit `ccbb21f`, making prior work distinguishable from capstone changes.

Verification combined unit tests, the official A2A SDK client, local scenarios with separate hub and Liaison processes, and real DeepSeek calls on Vertex AI. Mock runs checked the execution path; real-model runs checked generated answers. Gold questions exercised retrieval and citation validation, but their wording and rules changed after initial failures, so the final 10/10 is a regression baseline. Disclosure probes and five attacks compared guardrails on and off. Cloud checks covered Discord approvals, persistence, and access boundaries.

Two corrections mattered. The evaluator initially accepted correct names anywhere in a research report, including answers its conclusion rejected. After changing it to grade the conclusion and regrading saved runs, replay accuracy fell from 74% to 59%, below both baselines at 88%. Separately, the cloud boundary test exposed shared storage permissions; deployment changed to one service account, storage prefix, and credential per Liaison.

These results exposed limits in AI-generated implementations and evaluations. Wrong routing, file-level conflict detection, and crude stemming remain documented failures. Replay labels were AI-generated and still need human review. Saved runs support reproducible tables, but do not establish general reliability. This log was drafted with Codex from repository history and project records.
