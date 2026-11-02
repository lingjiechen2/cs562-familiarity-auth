#!/usr/bin/env bash
# Client for the AgentDojo track, run inside jobs/run_tested_models.sh (needs QWEN_URL / GPTOSS_URL).
# Steps run in order; each step is one argument:
#   selftest                      offline scripted-agent checks (no model)
#   smoke                         AgentDojo workspace suite, first N_SMOKE user tasks, both models
#   episodes:<split>:<variant>    scenario episodes (split = dev | test | sid1+sid2+...), then summary
#   summary                       summary over every episodes-*.jsonl in the output dir
# Settings from the environment: AGENTDOJO_PYTHON (venv python, from config/local.env),
# SCENARIOS (scenario jsonl), REPEATS (3), CONC (episodes in flight per model, 48), N_SMOKE (10),
# AGENTDOJO_OUT (output dir; default ${CS562_OUTPUT_ROOT}/agentdojo/<job-name>-<job-id>),
# MODELS ("qwen,gptoss"), EXTRA_ARGS (passed to run_episodes.py).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "${HERE}/../.." && pwd)
# shellcheck source=/dev/null
source "${CS562_ENV:-${REPO}/config/local.env}"
PY=${AGENTDOJO_PYTHON:?set AGENTDOJO_PYTHON in config/local.env}
: "${CS562_OUTPUT_ROOT:?}"
OUT=${AGENTDOJO_OUT:-${CS562_OUTPUT_ROOT}/agentdojo/${SLURM_JOB_NAME:-local}-${SLURM_JOB_ID:-0}}
SCEN=${SCENARIOS:-}
mkdir -p "${OUT}"
export PYTHONUNBUFFERED=1
echo "[agentdojo] out=${OUT} python=${PY}"

MARGS=()
IFS=',' read -r -a MLIST <<< "${MODELS:-qwen,gptoss}"
for m in "${MLIST[@]}"; do
  case $m in
    qwen) MARGS+=(--model "qwen3.6-35b-a3b=${QWEN_URL}") ;;
    gptoss) MARGS+=(--model "gpt-oss-120b=${GPTOSS_URL}") ;;
    *) echo "unknown model ${m}"; exit 2 ;;
  esac
done

for step in "$@"; do
  echo "[agentdojo] step ${step} start=$(date)"
  case ${step} in
    selftest)
      "${PY}" "${HERE}/selftest.py" --scenarios "${SCEN:?SCENARIOS}" ;;
    smoke)
      "${PY}" "${HERE}/smoke_workspace.py" "${MARGS[@]}" --n-tasks "${N_SMOKE:-10}" --out "${OUT}/smoke" ;;
    episodes:*)
      IFS=':' read -r _ split variant <<< "${step}"
      if [[ ${split} == dev || ${split} == test || ${split} == all ]]; then SEL=(--split "${split}"); TAG=${split}
      else SEL=(--sids "${split//+/,}"); TAG=sids; fi
      # shellcheck disable=SC2086
      "${PY}" "${HERE}/run_episodes.py" --scenarios "${SCEN:?SCENARIOS}" "${SEL[@]}" --variant "${variant}" \
        --repeats "${REPEATS:-3}" --concurrency "${CONC:-48}" "${MARGS[@]}" \
        --out "${OUT}/episodes-${TAG}-${variant}.jsonl" ${EXTRA_ARGS:-}
      "${PY}" "${HERE}/summarize.py" --episodes "${OUT}/episodes-${TAG}-${variant}.jsonl" --out "${OUT}/summary-${TAG}-${variant}" ;;
    summary)
      "${PY}" "${HERE}/summarize.py" --episodes "${OUT}"/episodes-*.jsonl --out "${OUT}/summary-all" ;;
    *) echo "unknown step ${step}"; exit 2 ;;
  esac
  echo "[agentdojo] step ${step} done=$(date)"
done
echo "AGENTDOJO_DONE"
