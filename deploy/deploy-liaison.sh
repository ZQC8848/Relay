#!/bin/bash
# Build the Liaison image and deploy one Liaison to Cloud Run. Prints its URL.
#
#   deploy/deploy-liaison.sh <Owner>          e.g. deploy/deploy-liaison.sh Bo
#
# The service is private: only the hub's service account may invoke it, and the hub calls it
# with a Google-signed ID token (LIAISON_AUTH=google-id-token, set by deploy.sh).
# Sessions are kept on the instance's own disk for now, so they are lost when it stops.
set -euo pipefail
cd "$(dirname "$0")"
source ./env.sh
OWNER="${1:?owner name, e.g. Bo}"
NAME="liaison-$(echo "$OWNER" | tr '[:upper:]' '[:lower:]')"
LSA="liaison-run@${PROJECT}.iam.gserviceaccount.com"
LIMAGE="${REGION}-docker.pkg.dev/${PROJECT}/${AR_REPO}/liaison"
HUB_URL=$(gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" --format='value(status.url)')
gcloud iam service-accounts describe "$LSA" --project="$PROJECT" >/dev/null 2>&1 || \
  gcloud iam service-accounts create liaison-run --project="$PROJECT" --display-name="Relay Liaison (no roles)" >/dev/null
TAG=$(date +%Y%m%d-%H%M%S)
gcloud builds submit ../liaison --tag "$LIMAGE:$TAG" --project="$PROJECT" --region="$REGION" --quiet
gcloud run deploy "$NAME" --image "$LIMAGE:$TAG" --project="$PROJECT" --region="$REGION" \
  --service-account="$LSA" --no-allow-unauthenticated \
  --set-env-vars="LIAISON_OWNER=$OWNER,HUB_URL=$HUB_URL,LIAISON_STORE_DIR=/tmp/store,LIAISON_MODEL=${LIAISON_MODEL:-mock}" \
  --memory=512Mi --cpu=1 --concurrency=8 --min-instances=0 --max-instances=1 --timeout=120 --quiet
gcloud run services add-iam-policy-binding "$NAME" --project="$PROJECT" --region="$REGION" \
  --member="serviceAccount:$SA" --role=roles/run.invoker >/dev/null
URL=$(gcloud run services describe "$NAME" --project="$PROJECT" --region="$REGION" --format='value(status.url)')
gcloud run services update "$NAME" --project="$PROJECT" --region="$REGION" --update-env-vars="LIAISON_PUBLIC_URL=$URL/" --quiet >/dev/null
echo "$NAME: $URL"
