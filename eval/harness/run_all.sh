#!/bin/bash
# Runs every configuration over the scripted teams and the history replay, a few at a time.
#
#   eval/harness/run_all.sh [model] [runs] [parallel]     defaults: mock 1 4
#
# The mock model is rule-based and gives the same reply every time, so one run of it is
# enough. A real model costs money: see eval/report/BUDGET.md before running it in full.
set -uo pipefail
cd "$(dirname "$0")/../.."
MODEL="${1:-mock}"; RUNS="${2:-1}"; PAR="${3:-4}"
LOGS=$(mktemp -d)
n=0
for config in $(liaison/.venv/bin/python eval/harness/run.py --list | awk '/^$/{exit} {print $1}'); do
  for set in team replay; do
    liaison/.venv/bin/python eval/harness/run.py --config "$config" --model "$MODEL" --runs "$RUNS" --set "$set" > "$LOGS/$config.$set.log" 2>&1 &
    n=$((n + 1))
    if [ $((n % PAR)) -eq 0 ]; then wait; fi
  done
done
wait
grep -h "correct" "$LOGS"/*.log | grep -c . | sed 's/$/ scenario runs finished/'
if grep -l "ERROR\|Traceback" "$LOGS"/*.log; then echo "the logs above have errors ($LOGS)"; exit 1; fi
echo "no run errors; logs in $LOGS"
