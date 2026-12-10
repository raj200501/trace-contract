#!/usr/bin/env bash
# CMA-v2 grading driver (plan_frozen.md §12, steps after the lock): smoke on CS-03, then the core stage and the GM stage,
# two repeats each, in the plan's task order, within one 5-hour budget across every audit call.
set -u
WT=<WT>
OUT=<OUT>
PY="env PYTHONPATH=src /home/user/trace-contract/.venv/bin/python -B"
BUDGET=18000
cd "$WT" || exit 2
START=$(date +%s)
echo "start $(date -u +%FT%TZ)"
$PY scripts/mutation_probe.py smoke tasks/CS-03 --out "$OUT" || { echo "smoke failed"; exit 3; }
W=$(/home/user/trace-contract/.venv/bin/python -I -c "import json,sys; print(json.load(open(sys.argv[1]))['workers'])" "$OUT/smoke/decision.json")
echo "workers=$W"
for stage in core gm; do
  for k in 1 2; do
    for t in CS-03 CS-01 CS-02 CS-04; do
      NOW=$(date +%s); LEFT=$((BUDGET - (NOW - START)))
      if [ "$LEFT" -le 0 ]; then echo "budget spent before $stage repeat $k $t"; break 3; fi
      echo "== $stage repeat $k $t, ${LEFT}s left, $(date -u +%T)"
      $PY scripts/mutation_probe.py audit tasks/$t --out "$OUT" --stage $stage --repeat $k --workers "$W" \
        --pair-wall-s 300 --budget-s "$LEFT"
      echo "rc=$?"
    done
  done
done
echo "end $(date -u +%FT%TZ), $(( $(date +%s) - START ))s"
