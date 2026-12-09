# The Researcher finds a contradiction in git, not by comparing sentences

**2026-12-08 ・ status: standing ・ scope: how a Liaison answers its own owner's question (`liaison/relay_liaison/researcher.py`, `research/`)**

## What forced the choice

A member asks their own Liaison a question about the team's work. The Liaison has to ask
teammates' Liaisons and put the answers together. Each of those Liaisons knows only its
owner's record. When Kai changes a file that Bo decided on, nothing in Bo's sessions says
so, and Bo's Liaison goes on reporting Bo's decision as landed, correctly by its own
rules. Somebody has to notice. The replies are also text written elsewhere, by a model
that may have read something hostile.

## Decision

One run is a fixed sequence, each step written to the trace: plan, dispatch, screen, check,
conflict, follow-up, revise.

- **Trigger.** The hub marks a question `self` when a member asks their own Liaison in
  person. A Liaison asking under its owner's id is not marked. No new endpoint: it is an
  ordinary hub task, `qca2a ask "<question>"`.
- **Plan.** Targets come from Agent Cards. Each Liaison publishes one skill per top-level
  directory its owner has committed to, tagged with the words of those commit subjects, plus
  one skill for words from sessions. The planner matches the question against them. A model
  may propose the plan; the proposal is kept only if every target has a Liaison and every
  question is of bounded length, and it is cut to three targets. No match means everyone
  is asked, and the plan says so.
- **Dispatch.** Every sub-question is a hub task sent with the Liaison's own credential. The
  hub applies its whole pipeline to it and counts it one hop down.
- **Screen.** A reply passes the hub's screening rules (ported to `research/screen.py`)
  before any field of it is parsed. A reply that trips one is set aside whole.
- **Check.** Cited commits are looked up in the Liaison's own clone, quote included. Cited
  session turns are the teammate's private record and are reported as not checkable here.
  Commits by the answering member after the answer's as-of time are flagged.
- **Conflict.** An answer labelled landed rests on a commit. If a later commit by somebody
  else, itself not reverted, changed one of the same files, the answer is overtaken.
- **Follow-up, revise.** One question per conflict, at most two: to the later commit's
  author if they were not heard, otherwise to the overtaken member ("anything since?"). If
  that member has nothing later, the conclusion is the later author's answer (or the commit
  subject, if they did not answer), and the report says what was dropped and why. If they
  do have something later, nobody is picked and both answers are shown.
- A target that needs its owner's approval is not waited for. The report names the task;
  the hub offers the answer to the asker's next session (`GET /ws/:id/tasks?unseen=1`).

## Alternatives rejected

- **Ask a model whether two answers contradict.** It would be the model's word against two
  cited answers, and a hostile reply could argue its case. Git already knows who changed
  the file last.
- **Let the Researcher read teammates' stores.** That is the thing the project exists to
  avoid ([ask-dont-read](ask-dont-read.md)).
- **Wait for approvals inside the run.** An owner may take hours; the asker's command would
  hang, and the hub already holds such tasks.
- **A separate research endpoint on the Liaison.** It would bypass the hub's pipeline and
  audit for the first hop.

## Consequences

- The conflict rule is file-level. Two unrelated edits to one file by two people read as
  one overtaking the other; the follow-up question and the printed reason are what let the
  owner see that. Two answers that disagree without either having a commit (both
  "discussed only") are not detected; both are shown side by side.
- The plan depends on English words in commit subjects. A member with no commits is found
  only by the session-word skill or by the ask-everyone fallback.
- Card skills are visible to the whole workspace. They hold single words taken from commit
  subjects and sessions, never sentences. A sensitive word in a session can still appear.
- A run costs up to five hub tasks (three targets, two follow-ups) and counts against the
  per-pair rate limit like any other caller.
- The run is synchronous: the owner's command returns when the run does, after up to five
  Liaison answers in sequence. Its duration with a real model has not been measured.
- The plan's "decision ledger" was not built. Cards are the only source for choosing.
