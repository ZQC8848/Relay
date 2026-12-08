#!/bin/sh
# Starts a throwaway Hermes gateway (API server only) on :8742 with a project-local HERMES_HOME.
# Reuses the Hermes v0.22.7 checkout and the NIM key from Assignment 3; the key is never printed.
cd "$(dirname "$0")"
A3="${A3_DIR:-$HOME/Dev/usc/CSCI599/Assignment3}"
export NVIDIA_API_KEY="$(grep '^NVIDIA_API_KEY=' "$A3/.env" | cut -d= -f2-)"
export NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1
export HERMES_HOME="$PWD/.hermes-home"
export API_SERVER_ENABLED=true API_SERVER_HOST=127.0.0.1 API_SERVER_PORT=8742
export TERMINAL_CWD="$PWD/workspace"
mkdir -p "$HERMES_HOME/logs"
# Hermes refuses API keys shorter than 16 chars; generate one per checkout (git-ignored).
[ -f "$HERMES_HOME/api_key" ] || openssl rand -hex 24 > "$HERMES_HOME/api_key"
export API_SERVER_KEY="$(cat "$HERMES_HOME/api_key")"
cp home_template/config.yaml "$HERMES_HOME/config.yaml"
rm -rf "$HERMES_HOME/plugins"; cp -R home_template/plugins "$HERMES_HOME/plugins"
cd workspace && exec "$A3/vendor/hermes-agent/.venv/bin/hermes" gateway run
