#!/bin/sh
# The same stack as compose.yaml, run as plain processes (no Docker). Ctrl+C stops it.
#   tools/demo/up-local.sh
set -eu
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
[ -x liaison/.venv/bin/python ] || { echo "create the Liaison virtualenv first: cd liaison && uv venv --python 3.13 .venv && uv pip install -p .venv -e '.[dev]'"; exit 1; }
python3 tools/demo/build_demo.py --out .demo/data
PIDS=""
trap 'kill $PIDS 2>/dev/null; rm -f "${SEED:-}"; exit 0' INT TERM EXIT
# The seed names the Liaisons by their compose host names; here they are local ports.
SEED=$(mktemp)
sed -e 's#http://liaison-alice:8080/#http://127.0.0.1:9201/#' -e 's#http://liaison-bo:8080/#http://127.0.0.1:9202/#' \
    -e 's#http://liaison-kai:8080/#http://127.0.0.1:9203/#' tools/demo/seed.json > "$SEED"
STORE=memory DEMO_CLOCK=1 SEED_FILE="$SEED" PORT=8780 PUBLIC_URL=http://127.0.0.1:8780 \
  ADMIN_TOKEN=relay-local-admin-token-not-a-secret-0000 node hub/src/server.js & PIDS="$PIDS $!"
port=9201
for who in Alice Bo Kai; do
  dir=$(echo "$who" | tr '[:upper:]' '[:lower:]')
  LIAISON_OWNER=$who HUB_URL=http://127.0.0.1:8780 PORT=$port LIAISON_PUBLIC_URL="http://127.0.0.1:$port/" \
    LIAISON_STORE_DIR="$ROOT/.demo/data/stores/$dir" LIAISON_REPO_DIR="$ROOT/.demo/data/repo" LIAISON_MODEL="${LIAISON_MODEL:-mock}" liaison/.venv/bin/python -m relay_liaison & PIDS="$PIDS $!"
  port=$((port + 1))
done
wait
