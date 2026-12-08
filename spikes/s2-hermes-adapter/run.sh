#!/bin/sh
# Starts Hermes (API server only), the A2A adapter, then the A2A client test.
cd "$(dirname "$0")"
[ -d .venv ] || { uv venv --python 3.13 .venv && uv pip install -q -p .venv -r requirements.txt; }
./start_hermes.sh > hermes.log 2>&1 & H=$!
trap 'kill $H $A 2>/dev/null' EXIT
for i in $(seq 1 60); do [ -f .hermes-home/api_key ] && curl -s -o /dev/null -m 2 http://127.0.0.1:8742/health && break; sleep 1; done
.venv/bin/python adapter.py & A=$!
sleep 2
.venv/bin/python client_test.py
