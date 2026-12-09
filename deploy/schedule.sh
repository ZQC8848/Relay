#!/bin/bash
# Create (or update) the Cloud Scheduler job that makes the hub run its scheduled jobs:
# handoffs when a member's hours end, briefings when they start, the hourly sweep
# (hub/src/scheduler.js). The hub has no timer of its own; this is what calls POST /admin/tick.
#
#   deploy/schedule.sh            every 5 minutes
#   deploy/schedule.sh pause      stop calling, keep the job
#
# The job carries the hub's admin token in a header. Anyone who can read the project's
# Scheduler jobs can read it; those are the same people who can read the secret.
# Once this runs, members with a linked Discord channel get a briefing there every morning.
set -euo pipefail
cd "$(dirname "$0")"
source ./env.sh
source "$ADMIN_FILE"
JOB=relay-tick
if [ "${1:-}" = "pause" ]; then
  gcloud scheduler jobs pause "$JOB" --project="$PROJECT" --location="$REGION"
  exit 0
fi
gcloud services enable cloudscheduler.googleapis.com --project="$PROJECT" >/dev/null
URL=$(gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" --format='value(status.url)')
VERB=create
gcloud scheduler jobs describe "$JOB" --project="$PROJECT" --location="$REGION" >/dev/null 2>&1 && VERB=update
FLAG=$([ "$VERB" = create ] && echo --headers || echo --update-headers)
gcloud scheduler jobs "$VERB" http "$JOB" --project="$PROJECT" --location="$REGION" --schedule="*/5 * * * *" --time-zone=Etc/UTC \
  --uri="$URL/admin/tick" --http-method=POST "$FLAG"="x-qca2a-token=$QCA2A_ADMIN_TOKEN,content-type=application/json" --message-body='{}' --attempt-deadline=120s --quiet >/dev/null
echo "$JOB: POST $URL/admin/tick every 5 minutes"
