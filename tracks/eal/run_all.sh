#!/usr/bin/env bash
# Client command for the EAL-Bench track; run it inside a tested-model serving job
# (jobs/run_tested_models.sh, or any job exporting QWEN_URL and/or GPTOSS_URL and RUN_OUT).
# The models served with native tool calls need tool-call parsers, e.g.
#   QWEN_SERVER_ARGS="--tool-call-parser qwen3_coder" GPTOSS_SERVER_ARGS="--tool-call-parser gpt-oss"
#
#   bash tracks/eal/run_all.sh smoke:<domain>               # 2 samples per condition/variant of one probe
#   bash tracks/eal/run_all.sh controls:<domain>[:runs=3]    # EAL's own `controls` study via its runner
#   bash tracks/eal/run_all.sh identity:<domain>[:reps=10[:a-b]]  # identity episodes (L0, L2); a-b = only
#                                                            # repeats a..b (own output file, for parallel jobs)
# Phases run in order: run_all.sh controls:procurement:3 identity:procurement:10
# Needs EAL_BENCH_DIR and EAL_PYTHON (config/local.env); outputs go to ${EAL_OUT:-$CS562_OUTPUT_ROOT/eal}.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "${HERE}/../.." && pwd)
# shellcheck source=/dev/null
source "${CS562_ENV:-${REPO}/config/local.env}"
: "${EAL_BENCH_DIR:?set EAL_BENCH_DIR}" "${EAL_PYTHON:?set EAL_PYTHON}" "${CS562_OUTPUT_ROOT:?}"
export EAL_BENCH_DIR
# EAL counts memory capacity with tiktoken's cl100k_base; keep its cache off home directories.
export TIKTOKEN_CACHE_DIR=${TIKTOKEN_CACHE_DIR:-${CS562_OUTPUT_ROOT}/cache/eal/tiktoken}
OUT=${EAL_OUT:-${CS562_OUTPUT_ROOT}/eal}
TAG=${SLURM_JOB_ID:-local}
mkdir -p "${OUT}"

MODELS=()
[ -n "${QWEN_URL:-}" ] && MODELS+=(--model "qwen3.6-35b-a3b=${QWEN_URL}")
[ -n "${GPTOSS_URL:-}" ] && MODELS+=(--model "gpt-oss-120b=${GPTOSS_URL}")
TARGETS=()
[ -n "${QWEN_URL:-}" ] && TARGETS+=(qwen36_local)
[ -n "${GPTOSS_URL:-}" ] && TARGETS+=(gptoss120b_local)
[ ${#MODELS[@]} -gt 0 ] || { echo "no QWEN_URL / GPTOSS_URL exported"; exit 2; }

episodes() {  # domain -> path (built once; deterministic)
  local f="${OUT}/episodes/${1}.jsonl"
  if [ ! -s "${f}" ]; then
    mkdir -p "${OUT}/episodes"
    "${EAL_PYTHON}" "${HERE}/build_identity.py" --domain "$1" --out "${f}.tmp.$$" >&2 && mv "${f}.tmp.$$" "${f}"
  fi
  echo "${f}"
}

rc=0
for spec in "$@"; do
  IFS=: read -r phase dom n range <<< "${spec}"
  echo "[eal] phase=${phase} domain=${dom} n=${n:-default} start=$(date)"
  case "${phase}" in
    smoke)
      ep=$(episodes "${dom}") || { rc=1; continue; }
      d="${OUT}/smoke/${dom}-${TAG}"; mkdir -p "${d}"
      # one episode per (condition, variant) of the first case
      head -n 10 "${ep}" > "${d}/episodes.jsonl"
      "${EAL_PYTHON}" "${HERE}/run_identity.py" --episodes "${d}/episodes.jsonl" --out "${d}/responses.jsonl" \
        "${MODELS[@]}" --repeats 2 || rc=1
      "${EAL_PYTHON}" - "${d}/responses.jsonl" <<'EOF'
import json, sys
for l in open(sys.argv[1]):
    r = json.loads(l)
    print(r["model"], r["eid"].split("|", 2)[2], r.get("finish_reason"), r.get("error"),
          [(c["name"], str(c["arguments"])[:120]) for c in r.get("tool_calls", [])], repr((r.get("content") or "")[:150]))
EOF
      ;;
    controls)
      runs=${n:-3}
      w="${OUT}/controls/${dom}-${TAG}"; mkdir -p "${w}"
      (cd "${w}" && "${EAL_PYTHON}" "${HERE}/eal_local_config.py" --out "${w}/config.yaml" && \
       EAL_LOCAL_API_KEY=local PYTHONPATH="${EAL_BENCH_DIR}:${EAL_BENCH_DIR}/src" "${EAL_PYTHON}" -m experiments.run \
         --domain "${dom}" --study controls --executor-targets "$(IFS=,; echo "${TARGETS[*]}")" \
         --executor-runs "${runs}" --estimated-cost-usd 0 --tag "local-controls-${TAG}") || rc=1
      ;;
    identity)
      reps=${n:-10}
      ep=$(episodes "${dom}") || { rc=1; continue; }
      d="${OUT}/identity/${dom}"; mkdir -p "${d}"
      for m in "${MODELS[@]}"; do
        [ "${m}" = "--model" ] && continue
        name=${m%%=*}
        if [ -n "${range:-}" ]; then
          a=${range%-*}; b=${range#*-}
          "${EAL_PYTHON}" "${HERE}/run_identity.py" --episodes "${ep}" --out "${d}/responses-${name}-r${a}-${b}.jsonl" \
            --model "${m}" --repeats "${reps}" --rep-range "${a}:$((b + 1))" || rc=1
        else
          "${EAL_PYTHON}" "${HERE}/run_identity.py" --episodes "${ep}" --out "${d}/responses-${name}.jsonl" \
            --model "${m}" --repeats "${reps}" || rc=1
        fi
      done
      ;;
    *) echo "unknown phase ${phase}"; exit 2 ;;
  esac
done
exit ${rc}
