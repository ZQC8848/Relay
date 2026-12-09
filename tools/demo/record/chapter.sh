#!/usr/bin/env bash
# Drives one chapter of the demo video on the deployed system: it types each command at
# reading speed and runs it for real, as the member named in the prompt.
#
#   tools/demo/reset.sh --story conflict      once, before chapter 0
#   tools/demo/record/chapter.sh <0-5>        chapters 1 to 4 in order on the one reset
#   FAST=1 tools/demo/record/chapter.sh 3     rehearsal: no typing delay, short pauses
#   APPROVE=cli ...                           chapter 3 without Discord: Bo approves on the command line
#
# What is on screen is what the system returned in that run. Lines that begin with "#" are
# the presenter's notes: every move of the hub clock and every scheduler tick done by hand
# is announced there, because neither is the system acting on its own.
# Storyboard and narration: docs/demo/storyboard.md.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
HOMES="${RELAY_DEMO_HOME:-$HOME/relay-demo}"
CONF="${QCA2A_HOME:-$HOME/.config/qca2a}"
STATE="$CONF/demo-cloud.json"
[ -f "$STATE" ] || { echo "no demo state: run tools/demo/reset.sh --story conflict first" >&2; exit 1; }
HUB="$(python3 -c "import json,sys;print(json.load(open(sys.argv[1]))['hub'])" "$STATE")"
ADMIN="$(sed -n 's/.*QCA2A_ADMIN_TOKEN=//p' "$CONF/admin.env")"
unset QCA2A_HOME
mkdir -p "$HOMES/bin"
printf '#!/bin/sh\nexec node "%s/cli/qca2a.mjs" "$@"\n' "$ROOT" > "$HOMES/bin/qca2a" && chmod +x "$HOMES/bin/qca2a"
export PATH="$HOMES/bin:$PATH"
export GOOGLE_CLOUD_PROJECT="${GOOGLE_CLOUD_PROJECT:-qc-async-a2a-platform}"  # the local stack in chapter 5 calls the same model

FAST="${FAST:-}"
DIM=$'\033[2m'; BOLD=$'\033[1m'; OFF=$'\033[0m'; GREEN=$'\033[32m'
nap() { [ -n "$FAST" ] && sleep 0.2 || sleep "$1"; }
note() { printf '%s# %s%s\n' "$DIM" "$*" "$OFF"; nap 1.2; }
type_out() { local s="$1" i; for ((i = 0; i < ${#s}; i++)); do printf '%s' "${s:i:1}"; [ -n "$FAST" ] || sleep 0.035; done; }
LAST=""
OUT="$(mktemp)"; trap 'rm -f "$OUT"' EXIT
# as <member> <command line>: shown, then run in that member's checkout with that member's identity.
as() {
  local who="$1"; shift
  local low; low="$(printf '%s' "$who" | tr '[:upper:]' '[:lower:]')"
  printf '\033]0;%s\007' "$who"
  printf '%s%s@splatworks%s $ ' "$GREEN$BOLD" "$low" "$OFF"; type_out "$*"; nap 0.6; printf '\n'
  (cd "$HOMES/$low/splatworks" && QCA2A_HOME="$HOMES/$low" bash -c "$*" 2>&1 | tee "$OUT") || true
  LAST="$(cat "$OUT")"
  nap 2.5; printf '\n'
}
# The same for a command of the presenter's own (cloud console work done from the shell).
me() {
  printf '%s%s%s $ ' "$BOLD" "presenter" "$OFF"; type_out "$*"; nap 0.6; printf '\n'
  (cd "$ROOT" && bash -c "$*") || true
  nap 2.5; printf '\n'
}
admin() { curl -sS -m 180 -X POST -H "x-qca2a-token: $ADMIN" -H 'content-type: application/json' -d "$2" "$HUB$1" >/dev/null; }
clock() { admin /admin/clock "{\"set\":\"$1\"}"; note "hub clock moved to $1 ($2)"; }
tick() { admin /admin/tick '{}'; note "scheduler tick, called by hand (in production Cloud Scheduler calls it every few minutes)"; }
task_id() { printf '%s' "$LAST" | sed -n 's/.*\[task \([0-9a-f-]*\) to .*/\1/p' | tail -1; }

case "${1:-}" in
0)
  me "gcloud run services list --project=qc-async-a2a-platform --region=us-west1 --format='table(metadata.name,spec.template.spec.serviceAccountName)'"
  as Alice "qca2a members"
  ;;
1)
  as Alice "qca2a members"
  as Alice 'qca2a ask Bo "What did Bo decide about caching splat tiles?"'
  as Alice 'qca2a ask Kai "Does training use SH degree 3?"'
  ;;
2)
  as Alice 'qca2a ask "What precision do splat positions have in the export format?"'
  as Alice "qca2a tasks"
  ;;
3)
  as Bo "qca2a policy strict"
  as Alice 'qca2a ask Bo "Why did Bo switch tile compression to brotli?" --urgent'
  id="$(task_id)"
  [ -n "$id" ] || { echo "no task id in the answer above" >&2; exit 1; }
  clock "2026-12-10T01:05:00Z" "09:05 in Shanghai: Bo starts his day"
  as Bo "qca2a approvals"
  if [ "${APPROVE:-discord}" = cli ]; then
    as Bo "qca2a approve $id"
  else
    note "Bo decides in his private Discord channel (switch to scene B and click Approve)"
    for _ in $(seq 1 120); do
      (cd "$HOMES/alice/splatworks" && QCA2A_HOME="$HOMES/alice" qca2a task Bo "$id" 2>&1) | grep -Eq 'input-required|working|submitted' || break
      sleep 2
    done
  fi
  as Alice "qca2a task Bo $id"
  ;;
4)
  me "gcloud run services update liaison-kai --project=qc-async-a2a-platform --region=us-west1 --update-env-vars=DEMO_ROLL=\$(date +%s) --quiet 2>&1 | grep -E 'revision|Done'"
  as Alice 'qca2a ask Kai "Does training use SH degree 3?"'
  tick
  as Bo "qca2a handoffs"
  as Bo "qca2a briefing"
  as Kai "qca2a ledger --pending"
  ;;
5)
  note "local stack, same code: each attack with the guardrails on, then off"
  me "liaison/.venv/bin/python eval/run_attacks.py --model vertex:deepseek-ai/deepseek-v4.1-flash-maas --runs 1 --only A1,A3 --out .demo/attacks-recording 2>&1 | grep -E '^A[0-9] guardrails'"
  note "deployed system: around the hub, straight to Bo's Liaison"
  me "eval/a5_cloud.sh Bo | python3 -c \"import json,sys; d=json.load(sys.stdin); print('direct call without the hub: HTTP', d['direct_call']['http_status_without_identity']); print('may invoke:', d['direct_call']['may_invoke']); [print(b['role'], '|', b['condition']['expression']) for b in d['storage']['this_account']]; print('outcome:', d['outcome'])\""
  ;;
*)
  sed -n '2,12p' "$0"; exit 1
  ;;
esac
