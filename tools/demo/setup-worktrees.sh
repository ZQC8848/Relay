#!/bin/sh
# Simulates three teammates on one machine: one demo repository, one git worktree per member,
# each pinned to its own qca2a identity. Needs the local stack (docker compose up).
#
#   tools/demo/setup-worktrees.sh           create or refresh .demo/
#   tools/demo/setup-worktrees.sh --reset   delete .demo/ first
#
# Result: .demo/alice, .demo/bo, .demo/kai. Open a Claude Code session in each; its hooks
# talk to the hub as that member. .demo/ is git-ignored.
set -eu
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
DEMO="$ROOT/.demo"
HUB="${HUB:-http://127.0.0.1:8780}"
QCA2A="node $ROOT/cli/qca2a.mjs"
[ "${1:-}" = "--reset" ] && rm -rf "$DEMO"

curl -sf -m 3 "$HUB/health" >/dev/null || { echo "hub not reachable at $HUB (docker compose up --build -d)"; exit 1; }

if [ ! -d "$DEMO/repo/.git" ]; then
  mkdir -p "$DEMO/repo"
  git -C "$DEMO/repo" init -q -b main
  git -C "$DEMO/repo" config user.name "Setup"
  git -C "$DEMO/repo" config user.email "setup@example.invalid"
  # Lets each worktree carry its own user.name.
  git -C "$DEMO/repo" config extensions.worktreeConfig true
  printf '# Splatworks\n\nDemo project for Relay: a web viewer for Gaussian splat scenes.\n' > "$DEMO/repo/README.md"
  printf '{\n  "hub": "%s",\n  "workspace": "ws_demo",\n  "name": "Splatworks"\n}\n' "$HUB" > "$DEMO/repo/.qca2a.json"
  git -C "$DEMO/repo" add . && git -C "$DEMO/repo" commit -q -m "Start the Splatworks demo project"
fi

for who in alice bo kai; do
  Name=$(node -e "const m=require('$ROOT/tools/demo/seed.json').members.find(x=>x.id==='m_$who');console.log(m.name)")
  Token=$(node -e "const m=require('$ROOT/tools/demo/seed.json').members.find(x=>x.id==='m_$who');console.log(m.token)")
  tree="$DEMO/$who"; home="$DEMO/home/$who"
  [ -d "$tree" ] || git -C "$DEMO/repo" worktree add -q -b "$who" "$tree"
  git -C "$tree" config --worktree user.name "$Name"
  git -C "$tree" config --worktree user.email "$who@example.invalid"
  # Seeded members never go through `join`, so their credentials file is written here.
  mkdir -p "$home" && chmod 700 "$home"
  (umask 077 && printf '{\n  "hubs": { "%s": { "token": "%s", "member": { "id": "m_%s", "name": "%s" } } }\n}\n' "$HUB" "$Token" "$who" "$Name" > "$home/credentials.json")
  (cd "$tree" && $QCA2A enable --home "$home" >/dev/null)
  echo "$Name: $tree"
done
echo "Check: (cd $DEMO/bo && $QCA2A members --home $DEMO/home/bo)"
