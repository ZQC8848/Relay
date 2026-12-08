# P0 spikes

Throwaway code that tested the three assumptions the design rests on. Results and their
consequences are recorded in [.ai/decisions/hub-relayed-a2a.md](../.ai/decisions/hub-relayed-a2a.md).
None of this is the capstone implementation.

| Spike | Question | Run | Result (2026-12-08) |
|---|---|---|---|
| `s1-a2a-relay` | Can the hub relay standard A2A without custom fields? | `./run.sh` | 11/11 passed |
| `s2-hermes-adapter` | Can an adapter drive Hermes from A2A and pause for approval? | `./run.sh` (needs `../Assignment3` with Hermes v0.22.7 and a NIM key) | 5/5 passed |
| `s3-cloud-run-invoker` | Can a Cloud Run Instance accept only the hub's service account? | `PROJECT=<id> ./run.sh` (creates and deletes cloud resources) | 3/3 passed with a project-level invoker grant |
