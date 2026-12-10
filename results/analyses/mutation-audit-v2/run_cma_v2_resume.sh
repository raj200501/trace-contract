#!/usr/bin/env bash
# Resume of the CMA-v2 grading driver after a container restart stopped run_cma_v2.sh at 04:15:34Z on 2026-12-09
# (start 03:05:26Z, so 4,208 s of the 18,000 s budget were spent). The smoke decision (workers=2) is reused, not re-run.
# Every audit call is resumable: a pair with a final record in results_r<k>.jsonl is not graded again. The completed
# core passes are re-entered first, as a no-op check that nothing is missing, in the frozen order.
set -u
WT=<WT>
OUT=<OUT>
PY="env PYTHONPATH=src /home/user/trace-contract/.venv/bin/python -B"
BUDGET=13792
cd "$WT" || exit 2
START=$(date +%s)
echo "resume $(date -u +%FT%TZ) after a container restart; ${BUDGET}s of the budget left"
W=$(/home/user/trace-contract/.venv/bin/python -I -c "import json,sys; print(json.load(open(sys.argv[1]))['workers'])" "$OUT/smoke/decision.json")
echo "workers=$W (from the smoke decision)"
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
echo "end $(date -u +%FT%TZ), $(( $(date +%s) - START ))s since the resume"
