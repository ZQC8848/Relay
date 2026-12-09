#!/bin/sh
# The same stack as compose.yaml, run as plain processes (no Docker). Ctrl+C stops it.
#   tools/demo/up-local.sh
#   DEMO_STORY=conflict tools/demo/up-local.sh    adds the day on which Kai overturns Bo (for research_scenario.py)
set -eu
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
[ -x liaison/.venv/bin/python ] || { echo "create the Liaison virtualenv first: cd liaison && uv venv --python 3.13 .venv && uv pip install -p .venv -e '.[dev]'"; exit 1; }
python3 tools/demo/build_demo.py --out .demo/data --story "${DEMO_STORY:-base}"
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
  # Each Liaison's own hub credential, from the seed. With it the Liaison can research for its owner.
  token=$(python3 -c "import json,sys; print(next(l['token'] for l in json.load(open('tools/demo/seed.json'))['liaisons'] if l['member']=='m_$dir'))")
  LIAISON_TOKEN=$token LIAISON_WORKSPACE=ws_demo LIAISON_OWNER=$who HUB_URL=http://127.0.0.1:8780 PORT=$port LIAISON_PUBLIC_URL="http://127.0.0.1:$port/" \
    LIAISON_STORE_DIR="$ROOT/.demo/data/stores/$dir" LIAISON_REPO_DIR="$ROOT/.demo/data/repo" LIAISON_MODEL="${LIAISON_MODEL:-mock}" liaison/.venv/bin/python -m relay_liaison & PIDS="$PIDS $!"
  port=$((port + 1))
done
wait
