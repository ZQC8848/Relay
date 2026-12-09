# The hub keeps the ledger and runs the clock; a Liaison's memory is a snapshot

**2026-12-08 ・ status: standing ・ scope: long-term memory and scheduled jobs (`hub/src/ledger.js`, `hub/src/scheduler.js`, `liaison/relay_liaison/state/snapshot.py`, `handoff.py`)**

## What forced the choice

Three things have to outlive a process: what the team decided, what each Liaison knows of
its owner's work, and the fact that a job was due. A Liaison on Cloud Run has a disk made
of memory, scales to zero, and accepts calls only from the hub. The design put the
scheduler inside each Liaison as Hermes cron jobs and snapshotted the Hermes home.

## Decision

- **Ledger at the hub, written only with the owner's yes.** `workspaces/<ws>/ledger`. A
  Liaison never writes to it. Decisions reach it two ways: the hub's handoff job files what
  the Liaison found as *proposals*, visible to their owner alone, and the owner approves or
  rejects each in person; or the owner writes an entry themself. A proposal's id is a hash
  of member, session and turn, so the same turn is proposed once. Superseding an entry
  marks the old one and keeps it. Entries pass the screening and redaction rules on the way
  in, because every Liaison in the workspace reads them. The Researcher's planner uses them
  as a reason to ask a member, ahead of card words.
- **A Liaison's store is copied whole to Cloud Storage.** One deterministic tar.gz per
  member (`LIAISON_SNAPSHOT=gs://bucket/prefix`), restored before the first request, saved
  before an upload is acknowledged. Deterministic packing lets an unchanged store skip the
  upload.
- **The scheduler is one hub function, `tick()`, called from outside.** It reads the hub
  clock, works out per member which boundary of their working hours passed since the last
  tick (in their own zone), and runs what is due: a handoff at the end, a briefing at the
  start, the sweep hourly. Cloud Scheduler calls `POST /admin/tick`; a demo calls it after
  moving the clock. The first tick for a member only notes where they are.
- **The hub writes every scheduled text from structured items.** For a handoff the Liaison
  returns decisions (each with the status git gives its turn's commit), open items and
  commits; the hub screens and redacts each item and composes the post. No model runs at
  the hub. The briefing is composed from hub state alone.
- **A handoff follows the owner's disclosure preset.** Under open and default it is
  published as a post marked as the Liaison's; it holds what the Liaison would tell a
  teammate who asked. Under strict it is held for the owner to publish or discard.

## Alternatives rejected

- **Cron inside each Liaison (the design).** An instance that scales to zero has no timer,
  and a Liaison with its own clock would not follow the virtual one. It would also have to
  write to the hub on its own initiative, which nothing else lets it do.
- **A Liaison writes ledger entries and the owner reviews afterwards.** Then the ledger
  holds whatever a model read into a session until someone notices.
- **A bucket mounted as the store directory (Cloud Storage FUSE).** No code, but every read
  in a retrieval becomes a network call, and a half-written file is visible to a reader.
- **Snapshot the Hermes home.** The Hermes backend runs with memory off; there is nothing
  in its home that an answer depends on. The session store is the memory.

## Consequences

- A snapshot is last-writer-wins. Two instances of one Liaison would overwrite each other;
  the deploy script pins `max-instances=1`.
- Saved on upload, maintenance and handoff, not after an answer. Summaries written while
  answering are rebuilt by the next instance. Measured: the same question gave a
  byte-identical answer before and after a new Cloud Run revision.
- All Liaisons shared one service account when this was written. Since 2026-12-08 each has
  its own, held to its own prefix of the one bucket; see `cloud-deployment.md`.
- A handoff's status is by the owner's own record: Bo's handoff says "landed" for a commit
  Kai later overtook. Only the Researcher sees that.
- The ledger proposal is the sentence the summarizer picked, verbatim. With the rule-based
  summarizer that includes sentences that merely contain a decision word.
- Working-hours boundaries ignore daylight-saving shifts on the day they happen.
- The Cloud Scheduler job carries the admin token in a header (`deploy/schedule.sh`). The
  job has been written and not created: once it runs, linked members get a Discord briefing
  every morning.
