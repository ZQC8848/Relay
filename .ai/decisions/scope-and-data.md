# Relay builds on QC-Async-A2A-Platform M1; Fragile is not used; hybrid inference is not claimed

**2026-12-08 ・ status: standing ・ scope: what the capstone is built from and evaluated on**

## What forced the choice

Assignment 4 must be original, not an extension of Assignment 3, and prepared for this
course. The project is individual.

## Decision

Start from the author's own M1 hub and CLI (v0.2.0, 2026-11-17). Claim A2A, agentic RAG,
human approval, planning with self-correction and long-term memory. Evaluate on synthetic
scenarios plus public, permissively licensed multi-author repositories.

## Why not the alternatives

| Alternative | Its case | Why not |
|---|---|---|
| Build the capstone on Fragile | Largest existing codebase | It is a six-person CSCI 566 project; reuse needs written permission and individual contribution cannot be separated |
| Replay Fragile's git history for evaluation | Real multi-author decisions the author knows well | Needs teammates' consent; the project should depend on nobody else |
| Claim hybrid cloud-local inference | Already built once | It was A3's core; reusing it reads as a continuation |
| One shared Cloud Run Instance for all Liaisons | Cheaper | "Only through the hub" would be enforced by code, not by IAM |

## What this rests on

| Assumption | Status | Evidence, or the check that would settle it |
|---|---|---|
| Starting from M1 is acceptable as prior personal work when marked in the README | Unverified | Ask on Piazza if in doubt; M1 predates the capstone release and was not written for a course |
| The final project may or must run on Google Cloud | Conflicting | Syllabus v27 A4 section says local or cloud; general submission policy says Google Cloud only. Ask on Piazza |

## What would reverse this

An instructor answer that prior personal code may not be used, in which case hub and CLI
are rewritten from the design.
