#!/bin/bash
# Build the hub image and deploy it to Cloud Run (create or update). Prints the hub URL.
# The service is public on the network; access control is the hub's own token check.
set -euo pipefail
cd "$(dirname "$0")"
source ./env.sh

TAG=$(date +%Y%m%d-%H%M%S)
gcloud builds submit ../hub --tag "$IMAGE:$TAG" --project="$PROJECT" --region="$REGION" --quiet

URL=$(gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" --format='value(status.url)' 2>/dev/null || true)
ENVS="STORE=firestore,GCP_PROJECT=$PROJECT,LIAISON_AUTH=google-id-token${URL:+,PUBLIC_URL=$URL}${DISCORD_PUBLIC_KEY:+,DISCORD_PUBLIC_KEY=$DISCORD_PUBLIC_KEY}"
# QCA2A_DEMO_CLOCK=1 deploys a demo hub: the admin may move its clock, and there is one
# instance at most so that every request sees the same time.
MAX=2
if [ "${QCA2A_DEMO_CLOCK:-}" = 1 ]; then ENVS="$ENVS,DEMO_CLOCK=1"; MAX=1; fi
SECRETS="ADMIN_TOKEN=admin-token:latest"
if gcloud secrets describe discord-bot-token --project="$PROJECT" >/dev/null 2>&1; then
  gcloud secrets add-iam-policy-binding discord-bot-token --project="$PROJECT" \
    --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor >/dev/null
  SECRETS="$SECRETS,DISCORD_BOT_TOKEN=discord-bot-token:latest"
fi
# --no-cpu-throttling: after a Discord click the hub replies within three seconds and runs
# the Liaison afterwards, which needs CPU once the response has been sent.
gcloud run deploy "$SERVICE" --image "$IMAGE:$TAG" --project="$PROJECT" --region="$REGION" \
  --service-account="$SA" --allow-unauthenticated \
  --set-env-vars="$ENVS" --set-secrets="$SECRETS" --no-cpu-throttling \
  --memory=512Mi --cpu=1 --concurrency=40 --min-instances=0 --max-instances=$MAX --timeout=300 --quiet
URL=$(gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" --format='value(status.url)')
echo "hub: $URL"
curl -fsS "$URL/health" && echo
