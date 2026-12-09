#!/bin/bash
# Build the Liaison image once and deploy one Liaison per owner to Cloud Run. Prints the URLs.
#
#   deploy/deploy-liaison.sh <Owner> [<Owner> ...]      e.g. deploy/deploy-liaison.sh Alice Bo Kai
#   LIAISON_MODEL=vertex:deepseek-ai/deepseek-v4.1-flash-maas deploy/deploy-liaison.sh Bo
#   QCA2A_WORKSPACE=ws_... deploy/deploy-liaison.sh Bo   with a secret liaison-token-bo: turns the Researcher on
#
# Each Liaison is its own private service with its own identity:
#   - only the hub's service account may invoke it (the hub calls with a Google-signed ID token);
#   - its service account liaison-<owner> may read and write objects under
#     gs://<project>-liaison-state/liaisons/<owner>/ and read repo/, and nothing else in the bucket
#     (IAM conditions on the object name), so one Liaison cannot read another's sessions;
#   - it may read its own hub credential (secret liaison-token-<owner>) and no other secret;
#   - with a vertex: model, it may call the model API in this project.
# The instance's disk is memory, so the store is copied to that prefix after every change and
# restored at start (relay_liaison/state/snapshot.py); the team repository is cloned at start
# from the bundle at repo/team.bundle when one has been uploaded (tools/demo/cloud.py).
set -euo pipefail
cd "$(dirname "$0")"
source ./env.sh
[ $# -ge 1 ] || { echo "usage: deploy/deploy-liaison.sh <Owner> [<Owner> ...]"; exit 1; }
LIMAGE="${REGION}-docker.pkg.dev/${PROJECT}/${AR_REPO}/liaison"
HUB_URL=$(gcloud run services describe "$SERVICE" --project="$PROJECT" --region="$REGION" --format='value(status.url)')
BUCKET="${PROJECT}-liaison-state"
MODEL="${LIAISON_MODEL:-mock}"
# Plain REST calls: `gcloud storage` does not load on every Python it ships against.
GCS=https://storage.googleapis.com/storage/v1
AUTH="authorization: Bearer $(gcloud auth print-access-token)"
if [ "$(curl -s -o /dev/null -w '%{http_code}' -H "$AUTH" "$GCS/b/$BUCKET")" != 200 ]; then
  curl -fsS -X POST -H "$AUTH" -H 'content-type: application/json' "$GCS/b?project=$PROJECT" -o /dev/null \
    -d "{\"name\":\"$BUCKET\",\"location\":\"$REGION\",\"iamConfiguration\":{\"uniformBucketLevelAccess\":{\"enabled\":true},\"publicAccessPrevention\":\"enforced\"}}"
fi
BUNDLE=""
[ "$(curl -s -o /dev/null -w '%{http_code}' -H "$AUTH" "$GCS/b/$BUCKET/o/repo%2Fteam.bundle")" = 200 ] && BUNDLE="gs://$BUCKET/repo/team.bundle"

TAG="${LIAISON_IMAGE_TAG:-}"
if [ -z "$TAG" ]; then
  TAG=$(date +%Y%m%d-%H%M%S)
  gcloud builds submit ../liaison --tag "$LIMAGE:$TAG" --project="$PROJECT" --region="$REGION" --quiet
fi

for OWNER in "$@"; do
  LOWER=$(echo "$OWNER" | tr '[:upper:]' '[:lower:]')
  NAME="liaison-$LOWER"
  LSA="$NAME@${PROJECT}.iam.gserviceaccount.com"
  gcloud iam service-accounts describe "$LSA" --project="$PROJECT" >/dev/null 2>&1 || {
    gcloud iam service-accounts create "$NAME" --project="$PROJECT" --display-name="Relay Liaison of $OWNER" >/dev/null
    sleep 8  # a new account is not usable in a policy straight away
  }
  # This account: its own prefix (read and write) and the team repository (read). The account
  # all Liaisons used to share loses its access to the bucket.
  curl -fsS -H "$AUTH" "$GCS/b/$BUCKET/iam?optionsRequestedPolicyVersion=3" | MEMBER="serviceAccount:$LSA" LOWER="$LOWER" BUCKET="$BUCKET" PROJECT="$PROJECT" python3 -c "
import json, os, sys
policy, member, low, bucket = json.load(sys.stdin), os.environ['MEMBER'], os.environ['LOWER'], os.environ['BUCKET']
shared = 'serviceAccount:liaison-run@' + os.environ['PROJECT'] + '.iam.gserviceaccount.com'
rows = []
for b in policy.get('bindings', []):
    b['members'] = [m for m in b['members'] if m not in (member, shared)]
    if b['members']:
        rows.append(b)
prefix = f'projects/_/buckets/{bucket}/objects/'
rows.append({'role': 'roles/storage.objectUser', 'members': [member], 'condition': {'title': f'own-prefix-{low}', 'expression': f'resource.name.startsWith(\"{prefix}liaisons/{low}/\")'}})
rows.append({'role': 'roles/storage.objectViewer', 'members': [member], 'condition': {'title': f'team-repo-{low}', 'expression': f'resource.name.startsWith(\"{prefix}repo/\")'}})
policy['bindings'], policy['version'] = rows, 3
print(json.dumps(policy))" | curl -fsS -X PUT -H "$AUTH" -H 'content-type: application/json' "$GCS/b/$BUCKET/iam" -d @- -o /dev/null

  ENVS="LIAISON_OWNER=$OWNER,HUB_URL=$HUB_URL,LIAISON_STORE_DIR=/tmp/store,LIAISON_MODEL=$MODEL,LIAISON_SNAPSHOT=gs://$BUCKET/liaisons,GOOGLE_CLOUD_PROJECT=$PROJECT"
  [ -n "$BUNDLE" ] && ENVS="$ENVS,LIAISON_REPO_BUNDLE=$BUNDLE"
  SECRET_FLAG="--clear-secrets"
  if [ -n "${QCA2A_WORKSPACE:-}" ] && gcloud secrets describe "liaison-token-$LOWER" --project="$PROJECT" >/dev/null 2>&1; then
    gcloud secrets add-iam-policy-binding "liaison-token-$LOWER" --project="$PROJECT" \
      --member="serviceAccount:$LSA" --role=roles/secretmanager.secretAccessor >/dev/null
    ENVS="$ENVS,LIAISON_WORKSPACE=$QCA2A_WORKSPACE"
    SECRET_FLAG="--set-secrets=LIAISON_TOKEN=liaison-token-$LOWER:latest"
  fi
  case "$MODEL" in vertex:*)
    gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$LSA" --role=roles/aiplatform.user --condition=None >/dev/null ;;
  esac
  gcloud run deploy "$NAME" --image "$LIMAGE:$TAG" --project="$PROJECT" --region="$REGION" \
    --service-account="$LSA" --no-allow-unauthenticated --set-env-vars="$ENVS" $SECRET_FLAG \
    --memory=512Mi --cpu=1 --concurrency=8 --min-instances=0 --max-instances=1 --timeout=300 --quiet
  gcloud run services add-iam-policy-binding "$NAME" --project="$PROJECT" --region="$REGION" \
    --member="serviceAccount:$SA" --role=roles/run.invoker >/dev/null
  URL=$(gcloud run services describe "$NAME" --project="$PROJECT" --region="$REGION" --format='value(status.url)')
  gcloud run services update "$NAME" --project="$PROJECT" --region="$REGION" --update-env-vars="LIAISON_PUBLIC_URL=$URL/" --quiet >/dev/null
  echo "$NAME: $URL"
done
