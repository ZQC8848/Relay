#!/bin/sh
# S3 spike: can a Cloud Run Instance (the always-on kind Hermes needs) be restricted so that
# only the hub's service account can invoke it?
#
#   PROJECT=<gcp-project> ./run.sh          deploy, test, clean up
#   PROJECT=<gcp-project> KEEP=1 ./run.sh   leave the resources in place for inspection
#
# Creates: one Cloud Run Instance (Google's public hello image), two service accounts and one
# project-level roles/run.invoker binding for the hub account. All removed on exit.
#
# Finding (2026-12-08): a roles/run.invoker binding on the Instance itself is accepted by gcloud
# but not honored at request time (403 "lacks run.instances.invoke" after 8 minutes). The same
# role granted on the project works within about a minute. INSTANCE_LEVEL=1 re-tests the former.
# Needs: gcloud auth login; roles to deploy Run, create service accounts and mint their tokens.
set -eu
: "${PROJECT:?set PROJECT to the GCP project id}"
REGION="${REGION:-us-west1}"
INST=relay-s3-liaison
# Fresh names per run: a service account recreated under a deleted name inherits confusing IAM state.
TAG="${TAG:-$(date +%H%M%S)}"
HUB_SA="relay-s3-hub-$TAG@$PROJECT.iam.gserviceaccount.com"
OTHER_SA="relay-s3-other-$TAG@$PROJECT.iam.gserviceaccount.com"
ME=$(gcloud config get-value account 2>/dev/null)
G="--project=$PROJECT"
pass=0; fail=0

cleanup() {
  [ "${KEEP:-0}" = 1 ] && { echo "KEEP=1: resources left in place"; return; }
  echo "--- cleanup"
  gcloud projects remove-iam-policy-binding "$PROJECT" --member="serviceAccount:$HUB_SA" \
    --role=roles/run.invoker --condition=None >/dev/null 2>&1 || true
  gcloud beta run instances delete "$INST" $G --region="$REGION" --quiet || true
  gcloud iam service-accounts delete "$HUB_SA" $G --quiet || true
  gcloud iam service-accounts delete "$OTHER_SA" $G --quiet || true
}
trap cleanup EXIT

echo "--- service accounts"
for n in hub other; do
  gcloud iam service-accounts describe "relay-s3-$n-$TAG@$PROJECT.iam.gserviceaccount.com" $G >/dev/null 2>&1 ||
    gcloud iam service-accounts create "relay-s3-$n-$TAG" $G --display-name="Relay S3 spike ($n)"
  gcloud iam service-accounts add-iam-policy-binding "relay-s3-$n-$TAG@$PROJECT.iam.gserviceaccount.com" $G \
    --member="user:$ME" --role=roles/iam.serviceAccountTokenCreator >/dev/null
done

echo "--- deploy instance with the invoker IAM check on"
gcloud beta run instances deploy "$INST" $G --region="$REGION" \
  --image=us-docker.pkg.dev/cloudrun/container/hello --port=8080 \
  --cpu=1 --memory=512Mi --invoker-iam-check
# The URL field name differs across beta releases; take the first run.app URL in the description.
URL=$(gcloud beta run instances describe "$INST" $G --region="$REGION" --format=json |
  grep -o 'https://[a-z0-9.-]*\.run\.app' | head -1)
[ -n "$URL" ] || { echo "could not read the instance URL"; exit 1; }
echo "url: $URL"

if [ "${INSTANCE_LEVEL:-0}" = 1 ]; then
  echo "--- grant run.invoker on the instance only (expected not to work)"
  gcloud beta run instances add-iam-policy-binding "$INST" $G --region="$REGION" \
    --member="serviceAccount:$HUB_SA" --role=roles/run.invoker >/dev/null
else
  echo "--- grant run.invoker on the project to the hub account only"
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$HUB_SA" \
    --role=roles/run.invoker --condition=None >/dev/null
fi

code() { curl -s -o /dev/null -m 20 -w '%{http_code}' "$@" "$URL/"; }
token() { gcloud auth print-identity-token --impersonate-service-account="$1" --audiences="$URL" 2>/dev/null; }

echo "--- wait for IAM to propagate (token minting, then the invoker grant)"
for i in $(seq 1 12); do
  HUB_T=$(token "$HUB_SA" || true); OTHER_T=$(token "$OTHER_SA" || true)
  [ -n "$HUB_T" ] && [ -n "$OTHER_T" ] && [ "$(code -H "Authorization: Bearer $HUB_T")" = 200 ] && break
  sleep 20
done
[ -n "${HUB_T:-}" ] && [ -n "${OTHER_T:-}" ] || { echo "could not mint test tokens"; exit 1; }
expect() { # name, wanted, got
  if [ "$2" = "$3" ]; then pass=$((pass+1)); echo "PASS $1 [$3]"; else fail=$((fail+1)); echo "FAIL $1 [wanted $2, got $3]"; fi
}

expect "anonymous request is rejected" 403 "$(code)"
expect "another service account in the same project is rejected" 403 "$(code -H "Authorization: Bearer $OTHER_T")"
expect "the hub service account is accepted" 200 "$(code -H "Authorization: Bearer $HUB_T")"

echo; echo "$pass/$((pass+fail)) passed"
[ "$fail" = 0 ]
