# Liaisons use DeepSeek V4.1 Flash, served from Google Cloud

**2026-12-08 ・ status: standing ・ scope: the model behind every Liaison; the evaluation judge is a separate, different model**

## What forced the choice

The owner chose DeepSeek and wants everything that can run on Google Cloud to run there.

## Decision

Call `deepseek-ai/deepseek-v4.1-flash-maas` through the platform's OpenAI-compatible
endpoint, location `global`:
`https://aiplatform.googleapis.com/v1/projects/<project>/locations/global/endpoints/openapi/chat/completions`.

## Why not the alternatives

| Alternative | Its case | Why not |
|---|---|---|
| The same model on NVIDIA NIM | Key already exists from Assignment 3; no cost | Inference leaves Google Cloud; free-tier rate limits would throttle evaluation runs |
| DeepSeek's own API | Vendor-direct, likely cheapest | Inference leaves Google Cloud; a new account and key |

Either remains a drop-in fallback: all three speak the OpenAI chat completions format.

## What this rests on

| Assumption | Status | Evidence, or the check that would settle it |
|---|---|---|
| The managed model supports tool calling | Verified 2026-12-08 | Direct request in `csci599-a3-f0kqlf`: two parallel tool calls with valid JSON arguments, a grounded answer after the tool results, tool calls while streaming, and JSON mode. About 1.4 s for the tool-call turn |
| No terms click-through blocks the first call | Verified 2026-12-08 | First request succeeded right after enabling `aiplatform.googleapis.com` |
| Price is about $0.30 per 1M input tokens and $1.20 per 1M output | Unverified | Third-party listings only. Read the project's billing report after a day of use |
| Education credit covers this usage | Unverified | Same billing report: check whether the SKU is offset by the credit |
| Hermes can call it | Unverified | The endpoint takes a short-lived Google access token, not a fixed API key. Hermes' custom provider expects a key, so a Liaison needs a small local proxy that attaches a fresh token (Assignment 3's router did the same job), or a Hermes provider that refreshes tokens |

## Accepted costs

Usage is billed per token to the project. The docs list only the `global` location, so
there is no regional pinning. The model is third-party and under separate terms.

## What would reverse this

The billing report shows the credit does not apply and the cost matters, or the token
refresh in front of Hermes proves fragile. Then fall back to NIM for development.
