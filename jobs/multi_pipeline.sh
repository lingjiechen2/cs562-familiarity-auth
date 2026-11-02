#!/usr/bin/env bash
# Run several eval_pipeline.sh specs in parallel against one serving job (small runs only).
#   multi_pipeline.sh <scenarios.jsonl> "<split> <repeats> <repr> <variant> <defense> [families]" ...
set -uo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
SCEN=$1; shift
export CONC=${CONC:-$(( ${CONC_TOTAL:-64} / $# ))}  # per pipeline and model
pids=(); i=0
for spec in "$@"; do
  # shellcheck disable=SC2086
  bash "${REPO}/jobs/eval_pipeline.sh" "${SCEN}" ${spec} > "${RUN_OUT}/pipeline-${i}.log" 2>&1 &
  pids+=($!); i=$((i + 1))
done
rc=0
for p in "${pids[@]}"; do wait "$p" || rc=1; done
for f in "${RUN_OUT}"/pipeline-*.log; do grep -E "EVAL_DONE|PIPELINE_DONE|Traceback|Error" "$f" | sed "s|^|[$(basename "$f")] |"; done
exit ${rc}
