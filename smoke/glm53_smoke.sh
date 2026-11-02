#!/usr/bin/env bash
#SBATCH --job-name=cs562-glm53-smoke
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gres=gpu:8
#SBATCH --cpus-per-task=64
#SBATCH --mem=0
#SBATCH --time=03:00:00
# GLM-5.3 (FP8) serving smoke test on one 8-GPU node with an SGLang >= 0.5.15 container
# (needs the glm_moe_dsa architecture), then generate 5 doc-email scenarios.
#
# Site-specific settings (paths, image) come from config/local.env (not tracked; copy
# config/local.env.example). Slurm account/partition/log path are passed at submit time:
#   sbatch --account=<acct> --partition=<part> --output=<log_dir>/%x-%j.out \
#          --export=ALL,CS562_REPO=$PWD smoke/glm53_smoke.sh
set -uo pipefail

REPO=${CS562_REPO:?set CS562_REPO to the repo root (sbatch copies the script, so its dirname is not usable)}
ENV_FILE=${CS562_ENV:-${REPO}/config/local.env}
# shellcheck source=/dev/null
source "${ENV_FILE}"
: "${CS562_OUTPUT_ROOT:?}" "${GLM_MODEL_PATH:?}" "${SGLANG_IMAGE:?}"

OUT=${CS562_OUTPUT_ROOT}/smoke/glm53-${SLURM_JOB_ID}
CACHE=${CS562_OUTPUT_ROOT}/cache
PORT=$((20000 + SLURM_JOB_ID % 20000))
mkdir -p "${OUT}" "${CACHE}"/{xdg,triton,inductor,flashinfer,tmp}

export HF_HUB_OFFLINE=1
export XDG_CACHE_HOME=${CACHE}/xdg TRITON_CACHE_DIR=${CACHE}/triton TORCHINDUCTOR_CACHE_DIR=${CACHE}/inductor
export FLASHINFER_WORKSPACE_BASE=${CACHE}/flashinfer TMPDIR=${CACHE}/tmp

echo "[smoke] node=$(hostname) port=${PORT} out=${OUT} start=$(date)"
srun --ntasks=1 --container-image="${SGLANG_IMAGE}" \
  --container-mounts="${GLM_MODEL_PATH}:/model:ro,${CS562_OUTPUT_ROOT}:${CS562_OUTPUT_ROOT}" \
  --container-env=XDG_CACHE_HOME,TRITON_CACHE_DIR,TORCHINDUCTOR_CACHE_DIR,FLASHINFER_WORKSPACE_BASE,TMPDIR,HF_HUB_OFFLINE \
  python3 -m sglang.launch_server --model-path /model --served-model-name glm-5.3 \
    --tp 8 --context-length 32768 --mem-fraction-static 0.85 \
    --reasoning-parser glm45 --trust-remote-code \
    --host 127.0.0.1 --port "${PORT}" > "${OUT}/server.log" 2>&1 &
SRV=$!

ready=0
for i in $(seq 1 360); do   # up to 60 min for load + graph capture
  if curl -sf "http://127.0.0.1:${PORT}/health" > /dev/null; then ready=1; break; fi
  if ! kill -0 ${SRV} 2>/dev/null; then echo "[smoke] server exited early"; break; fi
  sleep 10
done
if [ ${ready} -ne 1 ]; then
  echo "[smoke] SERVER_FAILED after $((i*10))s"; tail -n 80 "${OUT}/server.log"; kill ${SRV} 2>/dev/null; exit 1
fi
echo "[smoke] SERVER_READY after $((i*10))s at $(date)"

python3 "${REPO}/smoke/smoke_generate.py" --base-url "http://127.0.0.1:${PORT}/v1" --out "${OUT}" --effort low
rc=$?
echo "[smoke] client rc=${rc} end=$(date)"
grep -E "throughput|token usage" "${OUT}/server.log" | tail -n 5
kill ${SRV} 2>/dev/null; wait ${SRV} 2>/dev/null
exit ${rc}
