#!/usr/bin/env bash
#SBATCH --job-name=cs562-tested
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:4
#SBATCH --cpus-per-task=32
#SBATCH --mem=0
#SBATCH --time=04:00:00
# Serve the two tested models on one node (2 GPUs each, SGLang container) and run a client
# command against them. The client gets QWEN_URL / GPTOSS_URL / RUN_OUT in its environment.
#
#   sbatch --account=<acct> --partition=<part> --output=<log_dir>/%x-%j.out \
#          --export=ALL,CS562_REPO=$PWD jobs/run_tested_models.sh <client command ...>
# With no client command, runs harness/probe_models.py (serving smoke test).
set -uo pipefail

REPO=${CS562_REPO:?set CS562_REPO to the repo root}
# shellcheck source=/dev/null
source "${CS562_ENV:-${REPO}/config/local.env}"
: "${CS562_OUTPUT_ROOT:?}" "${SGLANG_IMAGE:?}" "${QWEN_MODEL_PATH:?}" "${GPTOSS_MODEL_PATH:?}"

export RUN_OUT=${RUN_OUT:-${CS562_OUTPUT_ROOT}/runs/${SLURM_JOB_NAME}-${SLURM_JOB_ID}}
CACHE=${CS562_OUTPUT_ROOT}/cache
mkdir -p "${RUN_OUT}" "${CACHE}"/{xdg,triton,inductor,flashinfer,tmp}
export HF_HUB_OFFLINE=1
export XDG_CACHE_HOME=${CACHE}/xdg TRITON_CACHE_DIR=${CACHE}/triton TORCHINDUCTOR_CACHE_DIR=${CACHE}/inductor
export FLASHINFER_WORKSPACE_BASE=${CACHE}/flashinfer TMPDIR=${CACHE}/tmp

P_QWEN=$((20000 + SLURM_JOB_ID % 20000))
P_GPTOSS=$((P_QWEN + 1))
[ "${P_GPTOSS}" -gt 39999 ] && P_GPTOSS=$((P_QWEN - 1))
export QWEN_URL=http://127.0.0.1:${P_QWEN}/v1 GPTOSS_URL=http://127.0.0.1:${P_GPTOSS}/v1
ENVS=XDG_CACHE_HOME,TRITON_CACHE_DIR,TORCHINDUCTOR_CACHE_DIR,FLASHINFER_WORKSPACE_BASE,TMPDIR,HF_HUB_OFFLINE

echo "[tested] node=$(hostname) qwen=${QWEN_URL} gptoss=${GPTOSS_URL} out=${RUN_OUT} start=$(date)"

launch() {  # name gpus model_path port extra_args...   (sets LAST_PID)
  local name=$1 gpus=$2 model=$3 port=$4; shift 4
  srun --overlap --ntasks=1 --container-image="${SGLANG_IMAGE}" \
    --container-mounts="${model}:/model:ro,${CS562_OUTPUT_ROOT}:${CS562_OUTPUT_ROOT}" \
    --container-env=${ENVS} \
    bash -c 'export CUDA_VISIBLE_DEVICES=$0; exec python3 -m sglang.launch_server "$@"' "${gpus}" \
      --model-path /model --served-model-name "${name}" \
      --tp 2 --context-length 32768 --mem-fraction-static 0.85 --trust-remote-code \
      --host 127.0.0.1 --port "${port}" "$@" > "${RUN_OUT}/server-${name}.log" 2>&1 &
  LAST_PID=$!
}
# Optional extra server flags, e.g. tool-call parsers for function-calling tracks:
#   QWEN_SERVER_ARGS="--tool-call-parser qwen3_coder" GPTOSS_SERVER_ARGS="--tool-call-parser gpt-oss"
# 8-GPU layout with two data-parallel replicas per model (submit with --gres=gpu:8):
#   QWEN_GPUS=0,1,2,3 GPTOSS_GPUS=4,5,6,7 QWEN_SERVER_ARGS="--dp-size 2" GPTOSS_SERVER_ARGS="--dp-size 2"
# shellcheck disable=SC2086
launch qwen3.6-35b-a3b "${QWEN_GPUS:-0,1}" "${QWEN_MODEL_PATH}" "${P_QWEN}" --reasoning-parser qwen3 ${QWEN_SERVER_ARGS:-}; PID_Q=${LAST_PID}
# shellcheck disable=SC2086
launch gpt-oss-120b "${GPTOSS_GPUS:-2,3}" "${GPTOSS_MODEL_PATH}" "${P_GPTOSS}" --reasoning-parser gpt-oss ${GPTOSS_SERVER_ARGS:-}; PID_G=${LAST_PID}

wait_ready() {  # name port pid
  for i in $(seq 1 240); do
    curl -sf "http://127.0.0.1:$2/health" > /dev/null && { echo "[tested] $1 READY after $((i*10))s"; return 0; }
    kill -0 "$3" 2>/dev/null || { echo "[tested] $1 SERVER_FAILED (exited)"; tail -n 60 "${RUN_OUT}/server-$1.log"; return 1; }
    sleep 10
  done
  echo "[tested] $1 SERVER_FAILED (timeout)"; tail -n 60 "${RUN_OUT}/server-$1.log"; return 1
}
wait_ready qwen3.6-35b-a3b "${P_QWEN}" "${PID_Q}"; rq=$?
wait_ready gpt-oss-120b "${P_GPTOSS}" "${PID_G}"; rg=$?
if [ $rq -ne 0 ] || [ $rg -ne 0 ]; then kill "${PID_Q}" "${PID_G}" 2>/dev/null; exit 1; fi

if [ $# -eq 0 ]; then set -- python3 "${REPO}/harness/probe_models.py"; fi
echo "[tested] client: $*"
"$@"
rc=$?
echo "[tested] client rc=${rc} end=$(date)"
kill "${PID_Q}" "${PID_G}" 2>/dev/null; wait 2>/dev/null
exit ${rc}
