#!/bin/sh
# The same stack as compose.yaml, run as plain processes (no Docker). Ctrl+C stops it.
#   tools/demo/up-local.sh
set -eu
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
[ -x liaison/.venv/bin/python ] || { echo "create the Liaison virtualenv first: cd liaison && uv venv --python 3.13 .venv && uv pip install -p .venv -e '.[dev]'"; exit 1; }
PIDS=""
trap 'kill $PIDS 2>/dev/null; exit 0' INT TERM EXIT
STORE=memory DEMO_CLOCK=1 SEED_FILE=tools/demo/seed.json PORT=8780 \
  ADMIN_TOKEN=relay-local-admin-token-not-a-secret-0000 node hub/src/server.js & PIDS="$PIDS $!"
port=9201
for who in Alice Bo Kai; do
  dir=$(echo "$who" | tr '[:upper:]' '[:lower:]')
  LIAISON_OWNER=$who HUB_URL=http://127.0.0.1:8780 PORT=$port LIAISON_PUBLIC_URL="http://127.0.0.1:$port/" \
    LIAISON_NOTES_DIR="tools/demo/notes/$dir" LIAISON_MODEL=mock liaison/.venv/bin/python -m relay_liaison & PIDS="$PIDS $!"
  port=$((port + 1))
done
wait
