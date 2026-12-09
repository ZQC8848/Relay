#!/bin/sh
# Starts what a Hermes-backed Liaison needs next to it: the model proxy and a Hermes
# gateway (API server only, localhost). With `--with-liaison` it also starts the Liaison
# itself, which is how the container runs; without, a test or eval script plays that part.
#
#   VERTEX_PROJECT=<project> liaison/hermes/start.sh [--with-liaison]
#
# HERMES_BIN        the hermes executable (default: hermes on PATH)
# HERMES_HOME       state directory (default: liaison/hermes/.home, git-ignored)
# RELAY_INTERNAL_URL  where the tool plugin calls back (default http://127.0.0.1:$PORT)
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PYTHON="${LIAISON_PYTHON:-$HERE/../.venv/bin/python}"
[ -x "$PYTHON" ] || PYTHON=python
export HERMES_HOME="${HERMES_HOME:-$HERE/.home}"
export PORT="${PORT:-8080}" PROXY_PORT="${PROXY_PORT:-8791}"
export API_SERVER_ENABLED=true API_SERVER_HOST=127.0.0.1 API_SERVER_PORT="${API_SERVER_PORT:-8742}"
export RELAY_INTERNAL_URL="${RELAY_INTERNAL_URL:-http://127.0.0.1:$PORT}"
mkdir -p "$HERMES_HOME/logs" "$HERMES_HOME/workspace"
# Two keys that never leave this container: Hermes' API key (it refuses fewer than 16
# characters) and the key of the tool callback. Generated once per home.
for name in api_key internal_key; do [ -f "$HERMES_HOME/$name" ] || (umask 077 && openssl rand -hex 24 > "$HERMES_HOME/$name"); done
export API_SERVER_KEY="$(cat "$HERMES_HOME/api_key")" RELAY_INTERNAL_KEY="$(cat "$HERMES_HOME/internal_key")"
sed "s#http://127.0.0.1:8791/v1#http://127.0.0.1:$PROXY_PORT/v1#" "$HERE/config.yaml" > "$HERMES_HOME/config.yaml"
rm -rf "$HERMES_HOME/plugins"; cp -R "$HERE/plugins" "$HERMES_HOME/plugins"
export TERMINAL_CWD="$HERMES_HOME/workspace"

PIDS=""
trap 'kill $PIDS 2>/dev/null; exit 0' INT TERM EXIT
(cd "$HERE/.." && exec "$PYTHON" -m relay_liaison.vertex_proxy) & PIDS="$PIDS $!"
(cd "$HERMES_HOME/workspace" && exec "${HERMES_BIN:-hermes}" gateway run) > "$HERMES_HOME/logs/gateway.out" 2>&1 & PIDS="$PIDS $!"
if [ "${1:-}" = "--with-liaison" ]; then
  (cd "$HERE/.." && LIAISON_BACKEND=hermes HERMES_URL="http://127.0.0.1:$API_SERVER_PORT" exec "$PYTHON" -m relay_liaison) & PIDS="$PIDS $!"
fi
wait
