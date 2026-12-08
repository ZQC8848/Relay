# Current state

**Last updated: 2026-12-08**

> This file expires. Update it at the end of a working session.

## Where things stand

Design is complete ([docs/design.html](../docs/design.html), checked against Syllabus v27
and Lecture 27). The repository holds documents only; no capstone code exists. M1 code
has not been copied in.

## Next step

Run the three spikes that could invalidate the design before building on it:

1. A2A SDK conformance through a relay (official SDK server and client with a proxy between).
2. Driving Hermes from an A2A server adapter, including pausing a task at input-required
   and resuming it after approval.
3. Restricting a Cloud Run Instance so only the hub's service account can invoke it.

## In flight / undecided

- Which model the Liaisons use (A3 used NVIDIA NIM with a working key).
- Which GCP project and how much education credit remains.
- Piazza: local versus Google Cloud for the final project.
- Assignment 4 due date is not in the syllabus or Lecture 27.

## Things that will bite you

- OBS is not installed on the development Mac (checked 2026-12-08); DaVinci Resolve,
  iMovie and Docker are.
- `plan.md` is local and git-ignored; a fresh clone does not have it.
- M1's `qca2a enable` binds hooks to the default credentials; simulating three members on
  one machine needs the planned `--home` option first.
