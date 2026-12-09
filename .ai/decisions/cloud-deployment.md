# On Google Cloud: one account and one storage prefix per Liaison, a fresh workspace per reset

**2026-12-08 ・ status: standing ・ scope: how the system is deployed, isolated, watched and put back to a known state for the demo**

## What forced the choice

The attack set left one result open: on the deployed system every Liaison ran as the same
service account and could read the whole bucket, so one Liaison's identity could read
another member's stored sessions (A5 in the cloud: partial). The demo also has to start
from exactly the same state every time it is recorded, on a hub whose clock can be moved.

## Decision

- **One Cloud Run service per member** (`liaison-alice`, `liaison-bo`, `liaison-kai`), each
  running as its own service account `liaison-<member>`. Only the hub's account may invoke
  them; they accept no unauthenticated call.
- **One bucket, conditions on the object name.** A member's account has
  `storage.objectUser` only where the object name starts with `liaisons/<member>/`, and
  `storage.objectViewer` only under `repo/`. The shared `liaison-run` account is removed
  from the bucket by the deploy script.
- **One secret per member** (`liaison-token-<member>`) holds that Liaison's hub credential,
  readable by that member's account alone. The admin token and the Discord bot token stay
  in their own secrets, readable by the hub's account. The model needs no key: each
  account has `aiplatform.user` and calls DeepSeek on Vertex with its own identity.
- **The team repository travels as a git bundle** at `repo/team.bundle`; a Liaison clones
  it when it starts (`LIAISON_REPO_BUNDLE`). A Liaison never receives a git credential.
- **The demo hub runs with a movable clock and at most one instance.** The clock's offset
  is written to the store on every change and read back at start, so a new revision keeps
  the demo's time.
- **Reset creates, it does not erase.** `tools/demo/reset.sh` makes a new workspace with
  three new members and new credentials, deletes each Liaison's snapshot, redeploys the
  Liaisons empty, and uploads the demo sessions through the hub at the hub time each
  member last synced. The hub has no route that deletes a workspace.
- **Monitoring is derived from logs the services already write**: the hub's audit lines and
  one `relay_run` line per Liaison run (seconds, model tokens; numbers only). Four
  log-based metrics, one dashboard, one alert on 5xx responses (`deploy/monitoring.py`),
  and the project's budget alert.
- **The demo console runs on the presenter's machine**, not in the cloud. A local process
  holds the admin token and serves the page on 127.0.0.1; it only sends GET requests.

## Why not the alternatives

| Alternative | Its case | Why not |
|---|---|---|
| One bucket per member | Isolation without IAM conditions; simpler to read | Three buckets to create and clean per team; the condition gives the same boundary and `eval/a5_cloud.sh` can check it from one policy |
| Cloud Run internal ingress plus a VPC for hub-to-Liaison calls | Liaisons unreachable from the internet at the network layer, not only by IAM | A VPC connector costs money while idle and spike S3 showed the IAM invoker check already refuses a direct call (403); left as hardening |
| A hub route that wipes a workspace | Reset would keep the same workspace id | A destructive admin route on a deployed hub, to save a line in the demo script; a new workspace is unreachable from the old one and costs nothing |
| Liaisons clone the repository from GitHub | No bundle step | Each Liaison would need a repository credential, and the demo history is generated, not hosted |
| Hosting the console on Cloud Run | A link anyone can open | It reads the audit log of every member; hosting it means building sign-in in front of the admin token |
| A custom metrics exporter | Exact spend in dollars on the dashboard | The log lines already carry the token counts; the dashboard shows tokens and states the price |

## What would reopen this

- More than one hub instance: the clock offset and the rate limiter are per process.
- A team repository too large to ship as one bundle at every start.
- A requirement that the console be shared: then it needs its own identity and a read-only
  audit route that is not the admin token.

## Known limitations

- A5 in the cloud is judged from one unauthenticated request and two access-policy reads.
  No request was made with a Liaison's own identity: the developer account lacks
  `iam.serviceAccountTokenCreator` on those accounts, and it was not granted for the test.
- Every Liaison account has `aiplatform.user` on the whole project; that is one shared
  model quota, not shared data.
- Liaison URLs are public addresses that refuse callers by IAM, not private addresses.
- Reset leaves earlier workspaces in the database. They are unreachable from the new one
  (new members, new credentials) but they are not deleted.
- Two resets agree on members, stored files and audit events. The time of a member's last
  upload differs by a fraction of a second, because the hub clock keeps running after it is
  set; the digest compares it to the minute.
- Outage drill (`tools/demo/outage.py`, `eval/results/faults/hub-outage.json`): the hub was
  unreachable for 609 s and came back as a new process. The answered task, the task
  waiting for approval and the audit log were intact, the approval was then given and the
  task completed, and the demo clock kept its offset. Two things it did not show: a
  question asked during the outage is refused (404), not queued, so the asker has to ask
  again; and the task meant to be in flight had already completed before ingress closed, so
  a task cut off in mid-dispatch was not observed (the hourly sweep is what would retry it).
- The 5xx alert has no notification channel; it opens an incident in the console only.
- The dashboard shows model tokens, not dollars. Token counts of two runs that overlap on
  one instance are split between their log lines arbitrarily; totals are right.
- `deploy/schedule.sh` (Cloud Scheduler calling `/admin/tick`) has not been run; in the demo
  the tick is called by hand.
