#!/usr/bin/env bash
#SBATCH --job-name=cs562-serve1
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=128G
#SBATCH --time=04:00:00
# Single-GPU variant of jobs/run_tested_models.sh: serves ONE tested model at TP1 and runs a client
# command against it. Same image, served name, reasoning parser, context length and memory fraction as
# the two-model job; only the tensor-parallel size differs. The client gets QWEN_URL / GPTOSS_URL /
# GEMMA_URL (whichever is served) and RUN_OUT in its environment.
#
#   sbatch --account=<acct> --partition=<part> --output=<log_dir>/%x-%j.out \
#          --export=ALL,CS562_REPO=$PWD jobs/serve_one_model.sh <qwen|gptoss|gemma> <client command ...>
# Extra server flags via QWEN_SERVER_ARGS / GPTOSS_SERVER_ARGS / GEMMA_SERVER_ARGS (e.g. tool-call parsers).
set -uo pipefail
REPO=${CS562_REPO:?set CS562_REPO to the repo root}
# shellcheck source=/dev/null
source "${CS562_ENV:-${REPO}/config/local.env}"
WHICH=$1; shift
export RUN_OUT=${RUN_OUT:-${CS562_OUTPUT_ROOT}/runs/${SLURM_JOB_NAME}-${SLURM_JOB_ID}}
CACHE=${CS562_OUTPUT_ROOT}/cache
[ "${PER_JOB_CACHE:-0}" = 1 ] && CACHE=${CACHE}/job-${SLURM_JOB_ID}  # separate compile caches for concurrent jobs
mkdir -p "${RUN_OUT}" "${CACHE}"/{xdg,triton,inductor,flashinfer,tmp}
export HF_HUB_OFFLINE=1
export XDG_CACHE_HOME=${CACHE}/xdg TRITON_CACHE_DIR=${CACHE}/triton TORCHINDUCTOR_CACHE_DIR=${CACHE}/inductor
export FLASHINFER_WORKSPACE_BASE=${CACHE}/flashinfer TMPDIR=${CACHE}/tmp
PORT=$((20000 + SLURM_JOB_ID % 20000))
ENVS=XDG_CACHE_HOME,TRITON_CACHE_DIR,TORCHINDUCTOR_CACHE_DIR,FLASHINFER_WORKSPACE_BASE,TMPDIR,HF_HUB_OFFLINE
case "${WHICH}" in
  qwen)   NAME=qwen3.6-35b-a3b; MODEL=${QWEN_MODEL_PATH}; RP=qwen3; EXTRA=${QWEN_SERVER_ARGS:-}; export QWEN_URL=http://127.0.0.1:${PORT}/v1 ;;
  gptoss) NAME=gpt-oss-120b; MODEL=${GPTOSS_MODEL_PATH}; RP=gpt-oss; EXTRA=${GPTOSS_SERVER_ARGS:-}; export GPTOSS_URL=http://127.0.0.1:${PORT}/v1 ;;
  gemma)  NAME=gemma-4-12b-it; MODEL=${GEMMA_MODEL_PATH}; RP=gemma4; EXTRA=${GEMMA_SERVER_ARGS:-}; export GEMMA_URL=http://127.0.0.1:${PORT}/v1 ;;
  *) echo "unknown model ${WHICH}"; exit 2 ;;
esac
echo "[serve1] node=$(hostname) model=${NAME} port=${PORT} out=${RUN_OUT} start=$(date)"
# shellcheck disable=SC2086
srun --overlap --ntasks=1 --container-image="${SGLANG_IMAGE}" \
  --container-mounts="${MODEL}:/model:ro,${CS562_OUTPUT_ROOT}:${CS562_OUTPUT_ROOT}" \
  --container-env=${ENVS} \
  python3 -m sglang.launch_server --model-path /model --served-model-name "${NAME}" \
    --tp 1 --context-length 32768 --mem-fraction-static 0.85 --trust-remote-code \
    --host 127.0.0.1 --port "${PORT}" --reasoning-parser "${RP}" ${EXTRA} > "${RUN_OUT}/server-${NAME}.log" 2>&1 &
PID=$!
ok=1
for i in $(seq 1 240); do
  curl -sf "http://127.0.0.1:${PORT}/health" > /dev/null && { echo "[serve1] ${NAME} READY after $((i*10))s"; ok=0; break; }
  kill -0 "${PID}" 2>/dev/null || { echo "[serve1] ${NAME} SERVER_FAILED (exited)"; break; }
  sleep 10
done
if [ ${ok} -ne 0 ]; then tail -n 60 "${RUN_OUT}/server-${NAME}.log"; kill "${PID}" 2>/dev/null; exit 1; fi
echo "[serve1] client: $*"
"$@"
rc=$?
echo "[serve1] client rc=${rc} end=$(date)"
kill "${PID}" 2>/dev/null; wait 2>/dev/null
exit ${rc}
