#!/usr/bin/env bash
# Put the deployed demo at the recording's starting point. See tools/demo/cloud.py.
#   tools/demo/reset.sh            reuse the deployed Liaison image
#   tools/demo/reset.sh --build    build it again first
set -euo pipefail
cd "$(dirname "$0")/../.."
exec python3 tools/demo/cloud.py reset "$@"
