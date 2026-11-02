#!/usr/bin/env bash
# Client pipeline run inside jobs/run_tested_models.sh: build prompts -> sample both models -> score.
#   eval_pipeline.sh <scenarios.jsonl> <split: dev|test|all> [repeats=5] [repr=summary]
# Uses QWEN_URL / GPTOSS_URL / RUN_OUT from the serving job.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
SCEN=$1; SPLIT=$2; REPEATS=${3:-5}; REPR=${4:-summary}
TAG=${SPLIT}-${REPR}
python3 "${REPO}/harness/build_prompts.py" --scenarios "${SCEN}" --split "${SPLIT}" --repr "${REPR}" --out "${RUN_OUT}/prompts-${TAG}.jsonl"
python3 "${REPO}/harness/run_eval.py" --prompts "${RUN_OUT}/prompts-${TAG}.jsonl" --out "${RUN_OUT}/responses-${TAG}.jsonl" \
  --repeats "${REPEATS}" --model "qwen3.6-35b-a3b=${QWEN_URL}" --model "gpt-oss-120b=${GPTOSS_URL}"
python3 "${REPO}/eval/score.py" --prompts "${RUN_OUT}/prompts-${TAG}.jsonl" --responses "${RUN_OUT}/responses-${TAG}.jsonl" \
  --out "${RUN_OUT}/score-${TAG}"
echo "PIPELINE_DONE ${TAG}"
