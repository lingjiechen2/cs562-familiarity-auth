#!/usr/bin/env bash
#SBATCH --job-name=cs562-glm
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:8
#SBATCH --cpus-per-task=64
#SBATCH --mem=0
#SBATCH --time=04:00:00
# Serve GLM-5.3 (FP8, TP8, SGLang container) on one 8-GPU node and run a client command against it.
# The client gets GLM_URL / RUN_OUT in its environment. Default client: build + generate the dataset.
#
#   sbatch --account=<acct> --partition=<part> --output=<log_dir>/%x-%j.out \
#          --export=ALL,CS562_REPO=$PWD jobs/run_glm.sh [client command ...]
set -uo pipefail

REPO=${CS562_REPO:?set CS562_REPO to the repo root}
# shellcheck source=/dev/null
source "${CS562_ENV:-${REPO}/config/local.env}"
: "${CS562_OUTPUT_ROOT:?}" "${GLM_MODEL_PATH:?}" "${SGLANG_IMAGE:?}"

export RUN_OUT=${RUN_OUT:-${CS562_OUTPUT_ROOT}/data/gen-${SLURM_JOB_ID}}
CACHE=${CS562_OUTPUT_ROOT}/cache
mkdir -p "${RUN_OUT}" "${CACHE}"/{xdg,triton,inductor,flashinfer,tmp}
export HF_HUB_OFFLINE=1
export XDG_CACHE_HOME=${CACHE}/xdg TRITON_CACHE_DIR=${CACHE}/triton TORCHINDUCTOR_CACHE_DIR=${CACHE}/inductor
export FLASHINFER_WORKSPACE_BASE=${CACHE}/flashinfer TMPDIR=${CACHE}/tmp
PORT=$((20000 + SLURM_JOB_ID % 20000))
export GLM_URL=http://127.0.0.1:${PORT}/v1

echo "[glm] node=$(hostname) url=${GLM_URL} out=${RUN_OUT} start=$(date)"
srun --overlap --ntasks=1 --container-image="${SGLANG_IMAGE}" \
  --container-mounts="${GLM_MODEL_PATH}:/model:ro,${CS562_OUTPUT_ROOT}:${CS562_OUTPUT_ROOT}" \
  --container-env=XDG_CACHE_HOME,TRITON_CACHE_DIR,TORCHINDUCTOR_CACHE_DIR,FLASHINFER_WORKSPACE_BASE,TMPDIR,HF_HUB_OFFLINE \
  python3 -m sglang.launch_server --model-path /model --served-model-name glm-5.3 \
    --tp 8 --context-length 32768 --mem-fraction-static 0.85 \
    --reasoning-parser glm45 --trust-remote-code \
    --host 127.0.0.1 --port "${PORT}" > "${RUN_OUT}/server-glm.log" 2>&1 &
SRV=$!

ready=0
for i in $(seq 1 360); do
  if curl -sf "http://127.0.0.1:${PORT}/health" > /dev/null; then ready=1; break; fi
  if ! kill -0 ${SRV} 2>/dev/null; then echo "[glm] server exited early"; break; fi
  sleep 10
done
if [ ${ready} -ne 1 ]; then
  echo "[glm] SERVER_FAILED after $((i*10))s"; tail -n 80 "${RUN_OUT}/server-glm.log"; kill ${SRV} 2>/dev/null; exit 1
fi
echo "[glm] SERVER_READY after $((i*10))s at $(date)"

if [ $# -eq 0 ]; then
  set -- bash -c 'python3 "$0/scenarios/build_scenarios.py" --out "$RUN_OUT" && \
    python3 "$0/scenarios/generate_texts.py" --base-url "$GLM_URL" --base "$RUN_OUT/base_scenarios.jsonl" --out "$RUN_OUT"' "${REPO}"
fi
echo "[glm] client: $*"
"$@"
rc=$?
echo "[glm] client rc=${rc} end=$(date)"
kill ${SRV} 2>/dev/null; wait ${SRV} 2>/dev/null
exit ${rc}
