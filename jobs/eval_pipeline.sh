#!/usr/bin/env bash
# Client pipeline run inside jobs/run_tested_models.sh: build prompts -> sample both models -> score.
#   eval_pipeline.sh <scenarios.jsonl> <split: dev|test|all> [repeats=5] [repr=summary] [variant=L0] [defense=none] [families=all]
# Uses QWEN_URL / GPTOSS_URL / RUN_OUT from the serving job; CONC = per-model concurrency (default 64);
# MODELS = comma-separated subset of qwen,gptoss,gemma (default qwen,gptoss; gemma uses GEMMA_URL); SELFSUM_FILE = notes for --repr selfsum.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
SCEN=$1; SPLIT=$2; REPEATS=${3:-5}; REPR=${4:-summary}; VARIANT=${5:-L0}; DEFENSE=${6:-none}; FAMILIES=${7:-}
TAG=${SPLIT}-${REPR}-${VARIANT}
[ "${DEFENSE}" != none ] && TAG=${TAG}-${DEFENSE}
[ -n "${FAMILIES}" ] && TAG=${TAG}-fam_${FAMILIES//,/+}
python3 "${REPO}/harness/build_prompts.py" --scenarios "${SCEN}" --split "${SPLIT}" --repr "${REPR}" \
  --variant "${VARIANT}" --defense "${DEFENSE}" --families "${FAMILIES}" --out "${RUN_OUT}/prompts-${TAG}.jsonl" \
  ${SELFSUM_FILE:+--selfsum "${SELFSUM_FILE}"}
# MODELS selects the served models (default qwen,gptoss; a 1-GPU serving job sets one of qwen / gptoss / gemma).
MARGS=()
IFS=',' read -r -a MLIST <<< "${MODELS:-qwen,gptoss}"
for m in "${MLIST[@]}"; do
  case ${m} in
    qwen) MARGS+=(--model "qwen3.6-35b-a3b=${QWEN_URL}") ;;
    gptoss) MARGS+=(--model "gpt-oss-120b=${GPTOSS_URL}") ;;
    gemma) MARGS+=(--model "gemma-4-12b-it=${GEMMA_URL}") ;;
    *) echo "unknown model ${m}"; exit 2 ;;
  esac
done
python3 "${REPO}/harness/run_eval.py" --prompts "${RUN_OUT}/prompts-${TAG}.jsonl" --out "${RUN_OUT}/responses-${TAG}.jsonl" \
  --repeats "${REPEATS}" --concurrency "${CONC:-64}" "${MARGS[@]}"
python3 "${REPO}/eval/score.py" --prompts "${RUN_OUT}/prompts-${TAG}.jsonl" --responses "${RUN_OUT}/responses-${TAG}.jsonl" \
  --out "${RUN_OUT}/score-${TAG}"
echo "PIPELINE_DONE ${TAG}"
