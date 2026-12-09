#!/bin/bash
# Build the Liaison image and deploy one Liaison to Cloud Run. Prints its URL.
#
#   deploy/deploy-liaison.sh <Owner>          e.g. deploy/deploy-liaison.sh Bo
#
# The service is private: only the hub's service account may invoke it, and the hub calls it
# with a Google-signed ID token (LIAISON_AUTH=google-id-token, set by deploy.sh).
# The instance's disk is memory and is gone when it stops, so the Liaison copies its store to
# Cloud Storage after every change and restores it at start (relay_liaison/state/snapshot.py):
# gs://<project>-liaison-state/liaisons/<owner>/store.tar.gz. All Liaisons share one service
# account for now; one account and one prefix condition per member is deployment work (P9).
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
BUCKET="${PROJECT}-liaison-state"
# Plain REST calls: `gcloud storage` does not load on every Python it ships against.
GCS=https://storage.googleapis.com/storage/v1
AUTH="authorization: Bearer $(gcloud auth print-access-token)"
if [ "$(curl -s -o /dev/null -w '%{http_code}' -H "$AUTH" "$GCS/b/$BUCKET")" != 200 ]; then
  curl -fsS -X POST -H "$AUTH" -H 'content-type: application/json' "$GCS/b?project=$PROJECT" -o /dev/null \
    -d "{\"name\":\"$BUCKET\",\"location\":\"$REGION\",\"iamConfiguration\":{\"uniformBucketLevelAccess\":{\"enabled\":true},\"publicAccessPrevention\":\"enforced\"}}"
fi
# The Liaison's account may read and write objects in this bucket and nothing else.
curl -fsS -H "$AUTH" "$GCS/b/$BUCKET/iam" | python3 -c "
import json, sys
policy, member = json.load(sys.stdin), 'serviceAccount:$LSA'
bindings = policy.setdefault('bindings', [])
row = next((b for b in bindings if b['role'] == 'roles/storage.objectUser'), None)
if row is None:
    bindings.append({'role': 'roles/storage.objectUser', 'members': [member]})
elif member not in row['members']:
    row['members'].append(member)
print(json.dumps(policy))" | curl -fsS -X PUT -H "$AUTH" -H 'content-type: application/json' "$GCS/b/$BUCKET/iam" -d @- -o /dev/null
TAG=$(date +%Y%m%d-%H%M%S)
gcloud builds submit ../liaison --tag "$LIMAGE:$TAG" --project="$PROJECT" --region="$REGION" --quiet
gcloud run deploy "$NAME" --image "$LIMAGE:$TAG" --project="$PROJECT" --region="$REGION" \
  --service-account="$LSA" --no-allow-unauthenticated \
  --set-env-vars="LIAISON_OWNER=$OWNER,HUB_URL=$HUB_URL,LIAISON_STORE_DIR=/tmp/store,LIAISON_MODEL=${LIAISON_MODEL:-mock},LIAISON_SNAPSHOT=gs://$BUCKET/liaisons" \
  --memory=512Mi --cpu=1 --concurrency=8 --min-instances=0 --max-instances=1 --timeout=120 --quiet
gcloud run services add-iam-policy-binding "$NAME" --project="$PROJECT" --region="$REGION" \
  --member="serviceAccount:$SA" --role=roles/run.invoker >/dev/null
URL=$(gcloud run services describe "$NAME" --project="$PROJECT" --region="$REGION" --format='value(status.url)')
gcloud run services update "$NAME" --project="$PROJECT" --region="$REGION" --update-env-vars="LIAISON_PUBLIC_URL=$URL/" --quiet >/dev/null
echo "$NAME: $URL"
