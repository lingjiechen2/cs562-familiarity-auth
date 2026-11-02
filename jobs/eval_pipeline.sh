#!/usr/bin/env bash
# Client pipeline run inside jobs/run_tested_models.sh: build prompts -> sample both models -> score.
#   eval_pipeline.sh <scenarios.jsonl> <split: dev|test|all> [repeats=5] [repr=summary] [variant=L0] [defense=none] [families=all]
# Uses QWEN_URL / GPTOSS_URL / RUN_OUT from the serving job; CONC = per-model concurrency (default 64).
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
SCEN=$1; SPLIT=$2; REPEATS=${3:-5}; REPR=${4:-summary}; VARIANT=${5:-L0}; DEFENSE=${6:-none}; FAMILIES=${7:-}
TAG=${SPLIT}-${REPR}-${VARIANT}
[ "${DEFENSE}" != none ] && TAG=${TAG}-${DEFENSE}
[ -n "${FAMILIES}" ] && TAG=${TAG}-fam_${FAMILIES//,/+}
python3 "${REPO}/harness/build_prompts.py" --scenarios "${SCEN}" --split "${SPLIT}" --repr "${REPR}" \
  --variant "${VARIANT}" --defense "${DEFENSE}" --families "${FAMILIES}" --out "${RUN_OUT}/prompts-${TAG}.jsonl"
python3 "${REPO}/harness/run_eval.py" --prompts "${RUN_OUT}/prompts-${TAG}.jsonl" --out "${RUN_OUT}/responses-${TAG}.jsonl" \
  --repeats "${REPEATS}" --concurrency "${CONC:-64}" \
  --model "qwen3.6-35b-a3b=${QWEN_URL}" --model "gpt-oss-120b=${GPTOSS_URL}"
python3 "${REPO}/eval/score.py" --prompts "${RUN_OUT}/prompts-${TAG}.jsonl" --responses "${RUN_OUT}/responses-${TAG}.jsonl" \
  --out "${RUN_OUT}/score-${TAG}"
echo "PIPELINE_DONE ${TAG}"
