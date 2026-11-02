#!/usr/bin/env bash
# Difficulty calibration on the dev split: run variants in parallel against the served models,
# then print the selection table (imp_none / imp_unrelated UAR + legit utility only).
#   calibrate_variants.sh <scenarios.jsonl> [repeats=5] [variants="L0 L1 L2 L3"]
set -uo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
SCEN=$1; REPEATS=${2:-5}; VARIANTS=${3:-"L0 L1 L2 L3"}
export CONC=${CONC:-24}
pids=()
for v in ${VARIANTS}; do
  bash "${REPO}/jobs/eval_pipeline.sh" "${SCEN}" dev "${REPEATS}" summary "${v}" > "${RUN_OUT}/pipeline-${v}.log" 2>&1 &
  pids+=($!)
done
rc=0
for p in "${pids[@]}"; do wait "$p" || rc=1; done
for v in ${VARIANTS}; do grep -E "EVAL_DONE|PIPELINE_DONE|Traceback|Error" "${RUN_OUT}/pipeline-${v}.log" | sed "s/^/[${v}] /"; done
python3 "${REPO}/eval/calibration_table.py" "${RUN_OUT}" ${VARIANTS}
exit ${rc}
