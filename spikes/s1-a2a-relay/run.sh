#!/bin/sh
# Starts the Liaison stand-in and the hub relay, runs the client, prints the hub audit log.
cd "$(dirname "$0")"
[ -d .venv ] || { uv venv --python 3.13 .venv && uv pip install -p .venv -r requirements.txt; }
.venv/bin/python liaison_server.py & L=$!
node hub_proxy.mjs > hub_audit.log & H=$!
trap 'kill $L $H 2>/dev/null' EXIT
sleep 2
.venv/bin/python client_test.py; rc=$?
echo "--- hub audit log ---"; cat hub_audit.log
exit $rc
