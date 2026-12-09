# Discord approvals: buttons over the Interactions endpoint, the channel names the owner

**Decided: 2026-12-08**

## Context

An owner has to be reachable when away from the terminal. The plan named Discord: a
message with Approve, Deny and "Always allow this kind". The hub runs on Cloud Run, where
a process that only holds a websocket open is throttled or stopped. The team's Discord is
one account, one bot and three private channels.

## Decision

- **Out: REST. In: the Interactions endpoint.** The hub posts with the bot token and
  receives button clicks at `POST /discord/interactions`. Discord signs each call
  (Ed25519); the hub verifies with the application's public key using `node:crypto`. No
  gateway connection, no library, no dependency.
- **The channel identifies the owner.** An admin links each member to a channel
  (`POST /admin/discord`), one member per channel, optionally with a Discord user id. A
  click counts only if it comes from the channel linked to the task's owner and, when a
  user id is linked, from that user. Any other click gets a private "not yours to decide",
  changes nothing, and is audited.
- **A click is the same decision as the CLI's.** It goes through `approvals.decide` with
  the owner's identity and `via: discord`. The hub still holds the task and starts the
  fresh Liaison run; the original task completes.
- **Answer Discord first, run the Liaison after.** Discord allows three seconds; a Liaison
  run can take fourteen. The decision is recorded, the task is parked as `submitted` with a
  retry time, Discord gets its reply, and the run follows. If the process stops in between,
  the sweep picks the task up.
- **Urgent now, the rest in a digest.** The asker may mark a question urgent
  (`qca2a ask --urgent`); only then is the owner pushed at once. Other requests wait in the
  queue and are sent by `POST /admin/digest`, which a scheduler calls at the owner's start
  of day. Each request is sent once.
- **"Always allow" asks twice.** The first click replaces the buttons with a confirmation
  that spells out the rule; only the second creates it. Cancel restores the buttons.
- **The asker hears the end.** When a held question is decided or expires, the asker's
  channel gets a line with the task id.
- **Discord cannot hold anything up.** If a post fails, the request stays in the queue
  (`qca2a approvals`), the failure is audited, and the next digest tries again.

Text from a question is shown quoted, with markup characters removed and all mentions
disabled, so a question cannot ping a channel or dress itself up as part of the bot's message.

## Alternatives rejected

- **A gateway bot (websocket).** Needs an always-on instance and a Discord library, for
  nothing the endpoint does not give.
- **Identify the owner by Discord user only.** With one human account behind three
  members it identifies nobody. The channel does, and a user id can be added on top.
- **Do the Liaison run inside the three seconds, or reply "thinking" and edit later.** The
  first fails on slow runs; the second needs a follow-up webhook call for no gain, since
  the answer goes to the asker, not to the owner.

## Consequences

- "A non-owner's click does nothing" is tested with signed, constructed interactions
  (another channel, another user, an unlinked channel, a forged signature), not with a
  second human account. Say so wherever this is reported.
- On Cloud Run the run that follows the reply needs CPU after the response is sent, so the
  hub is deployed with `--no-cpu-throttling` (billed for the instance's lifetime, still
  scaling to zero). The sweep remains the fallback if the instance stops in between.
- Verified against Discord on 2026-12-08, with the hub and Bo's Liaison on Cloud Run and
  Firestore: Discord accepted the endpoint (its signed ping, and its deliberately bad one);
  an urgent request arrived in the owner's channel at once and a non-urgent one only after
  `POST /admin/digest`; Approve completed the original task with the transcript; "Always
  allow" asked twice, created the rule, and the asker's next request was not held; Deny
  completed the task without the transcript; the asker's channel got a line each time. The
  audit log shows those decisions as `via: discord`.
- Still constructed only: a click from the wrong channel or the wrong user. Messages go to
  the owner's private channel, so producing a real stray click needs a second account in it.
- The interactions route is the only one that takes no Relay token. It exists only when
  `DISCORD_PUBLIC_KEY` is set.
