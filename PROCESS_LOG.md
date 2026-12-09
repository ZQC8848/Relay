# Process Log

Qinchuan Zhang — individual contributor

Development: December 8–9, 2026

**AI tools used.** I used Claude for implementation, debugging, tests, evaluation scripts, deployment tooling, and documentation drafts. Codex helped draft and revise this log from repository records. DeepSeek V4.1 Flash on Vertex AI was Relay's runtime model and the model evaluated.

**Development narrative.** I set the scope and architectural constraints, then worked through feasibility spikes, the A2A gateway, session retrieval, disclosure approvals, research, memory, guardrails, evaluation, and cloud deployment. Implementation requests were staged around those milestones, with decisions recorded in [decision records](.ai/decisions/).

**AI-generated code attribution.** Claude generated substantial capstone code across `hub/`, `liaison/`, `cli/`, `eval/`, `deploy/`, and `tools/`, including tests. My pre-existing M1 hub and CLI entered separately in commit `ccbb21f`; later changes are distinguishable through Git. AI assistance extended beyond isolated snippets; this submission does not represent independently handwritten implementation throughout.

**Verification narrative.** Verification used unit tests, the official A2A SDK client, local process-based scenarios, real-model runs, disclosure probes, and five attacks with guardrails on and off. Cloud checks covered approvals, persistence, and access boundaries. Fixing a grader that credited discarded answers reduced replay accuracy from 74% to 59%, below both baselines at 88%. Storage isolation was strengthened to separate Liaison identities and permissions. Gold questions were tuned after failures; their final 10/10 is a regression baseline. AI-generated replay labels still need human review.

**What I learned.** I learned that the evaluator itself needs verification, synthetic success can hide poor generalization, and data isolation depends on deployed permissions as well as application rules. Saved traces make failures inspectable; remaining routing, conflict-detection, and stemming failures limit reliability.
