#!/usr/bin/env bash
# Client for jobs/run_glm.sh: rebuild the base, regenerate only some families / sids with GLM-5.3,
# and merge them into an earlier dataset (other scenarios keep their text unchanged).
#   regen_subset.sh <old scenarios.jsonl> <family-or-sid,...>
# Output: $RUN_OUT/scenarios.jsonl (regenerated subset) and $RUN_OUT/scenarios_merged.jsonl
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
OLD=$1; ONLY=$2
python3 "${REPO}/scenarios/build_scenarios.py" --out "${RUN_OUT}"
python3 "${REPO}/scenarios/generate_texts.py" --base-url "${GLM_URL}" --base "${RUN_OUT}/base_scenarios.jsonl" \
  --out "${RUN_OUT}" --only "${ONLY}"
python3 "${REPO}/scenarios/merge_regen.py" "${RUN_OUT}/base_scenarios.jsonl" "${OLD}" \
  "${RUN_OUT}/scenarios.jsonl" "${RUN_OUT}/scenarios_merged.jsonl"
python3 "${REPO}/scenarios/reaudit.py" "${RUN_OUT}/scenarios_merged.jsonl" 0
