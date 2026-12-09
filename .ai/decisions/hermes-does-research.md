# Hermes searches and drafts; the Liaison checks and labels

**Decided: 2026-12-08**

## Context

The Liaison was planned as a Hermes agent. P3 shipped it as a plain A2A server that calls
the model itself for four narrow jobs (summarize, sufficient, compose, supports). The open
question was where Hermes goes: around the whole Spokesperson, or inside it.

Hermes is a general agent. By default it has a shell, file access, a browser and its own
memory. A Liaison reads text written by other people (teammates' questions, old
transcripts) and must not be steerable by it.

## Decision

With `LIAISON_BACKEND=hermes`, one question is one Hermes run (`POST /v1/runs`). Hermes
does the part that is agentic: it decides which rung to search (summaries, transcripts,
git), with what words, and when it has enough, then writes a draft `{claim, citations}`.

Everything that makes an answer trustworthy stays outside Hermes, in the Liaison, unchanged:

- **One tool.** Hermes gets `relay_search` and nothing else (`platform_toolsets.api_server:
  [relay]`, tool bridge off, memory off). The tool is a plugin that calls back into the
  Liaison over localhost with a per-container key; the search runs in the Liaison, which
  records every call in the answer's trace and caps a run at eight searches.
- **Citations are checked.** The draft's quotes must exist in the record, as before; one
  retry that names what was wrong, then the answer is withheld.
- **The status label is computed by rule** from git and the sessions, as before
  ([status-by-rule](status-by-rule.md)). Hermes is told not to judge it.
- **Approvals stay at the hub** ([hub-owns-tasks](hub-owns-tasks.md)). Hermes' own approval
  gate, proven in spike S2, is not used: it waits minutes, an owner may take hours.

The model is reached through a small local proxy (`relay_liaison/vertex_proxy.py`) that
attaches a fresh Google access token, because Hermes' custom provider sends a fixed key and
the platform's tokens expire within the hour. The proxy also reports which tools the agent
offered the model, which is how "one tool" is verified and not just configured.

`LIAISON_BACKEND=direct` (the default) keeps the P3 path: the ladder climbs by rule and
the model writes the draft. Tests, CI and the compose demo use it; it needs no Hermes.

## Alternatives rejected

- **Hermes wraps the Spokesperson as one tool.** Hermes would add a model round trip and
  decide nothing. It would be Hermes in name only.
- **The four model jobs become four Hermes tools.** The check and the label would then run
  when the agent chooses to call them. They have to run every time.
- **Hermes with its default tools, behind a `pre_tool_call` gate.** A gate is a list of what
  to block. Not offering the tools is a shorter list.

## Consequences

- Cost. Ten gold questions: 32 agent model calls, about 47k prompt tokens (Hermes' own
  system prompt is sent on every call), against about 9k for the direct path. Latency 4 to
  14 seconds a question against 2 to 5.
- One run at a time per Liaison (a lock), so that a tool call always belongs to the run in
  progress. A Liaison serves one owner; if it ever serves load, key the callback by run.
- A failed or unreachable Hermes yields "I could not look this up just now", not "no
  record". The second would be a claim about the owner's work.
- The Hermes image (`liaison/Dockerfile.hermes`) is 1.1 GB and needs Python 3.14 (Hermes'
  lock file); the plain image stays on 3.13. Hermes is pinned to the commit of v0.22.7.
- What Hermes searched with is the agent's choice and varies between runs. The label does
  not: it is computed from the cited evidence and the repository.
