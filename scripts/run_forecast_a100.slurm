#!/bin/bash
#SBATCH --job-name=cp_forecast
#SBATCH --partition=iirmas-gpu
#SBATCH --qos=iirmas-gpu
#SBATCH --comment=public_cluster
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --gres=gpu:a100:1
#SBATCH --time=12:00:00
#SBATCH --output=slurm-forecast-%j.out
#SBATCH --error=slurm-forecast-%j.err

set -euo pipefail

PROJECT_ROOT=/home/ud202670025/CP-202611-upgraded-deep-learning
PROJECT_DIR=${PROJECT_ROOT}/cp-202611
IMAGE=/home/ud202670025/containers/verl_vllm017_latest.sif
DRIVER_LIB=/opt/app/nvidia/550.54.14/lib
VENV=/home/ud202670025/.venvs/cp202611-forecast-v052
RUN_ROOT=${PROJECT_DIR}/artifacts/forecast_benchmark/slurm_${SLURM_JOB_ID}
BASELINE_ROOT=${PROJECT_DIR}/artifacts/forecast_benchmark/slurm_198883

mkdir -p "${RUN_ROOT}"

echo "===== Job information ====="
echo "Job ID: ${SLURM_JOB_ID}"
echo "Host: $(hostname)"
echo "Start: $(date --iso-8601=seconds)"
echo "Project: ${PROJECT_DIR}"
echo "Image: ${IMAGE}"
echo "Output: ${RUN_ROOT}"
echo "CUDA_VISIBLE_DEVICES: ${CUDA_VISIBLE_DEVICES:-<unset>}"
echo "SLURM_CPUS_PER_TASK: ${SLURM_CPUS_PER_TASK:-<unset>}"

for required_path in "${PROJECT_DIR}" "${IMAGE}" "${DRIVER_LIB}"; do
    if [[ ! -e "${required_path}" ]]; then
        echo "ERROR: required path does not exist: ${required_path}" >&2
        exit 2
    fi
done
if ! command -v singularity >/dev/null 2>&1; then
    echo "ERROR: singularity is not available in PATH" >&2
    exit 2
fi

echo
echo "===== Host NVIDIA status ====="
nvidia-smi

# Singularity inherits this environment variable. The explicit bind is required
# by this cluster because the NVIDIA 550 driver libraries live outside standard paths.
export SINGULARITY_BINDPATH=${DRIVER_LIB}:${DRIVER_LIB}
export OMP_NUM_THREADS=16
export MKL_NUM_THREADS=16
export OPENBLAS_NUM_THREADS=16
export NUMEXPR_NUM_THREADS=16
export TOKENIZERS_PARALLELISM=false
export SINGULARITYENV_PYTHONPATH="${PROJECT_DIR}:${PYTHONPATH:-}"
export SINGULARITYENV_LD_LIBRARY_PATH="/host_nvidia_lib:/usr/local/cuda/lib64"

echo
echo "===== Persistent Python environment ====="
singularity exec --nv --bind "${DRIVER_LIB}:/host_nvidia_lib" "${IMAGE}" bash -lc "
    set -euo pipefail
    export LD_LIBRARY_PATH=${DRIVER_LIB}:\${LD_LIBRARY_PATH:-}
    if [[ ! -x '${VENV}/bin/python' ]]; then
        python -m venv --system-site-packages '${VENV}'
    fi
    source '${VENV}/bin/activate'
    if [[ ! -f '${VENV}/.cp_forecast_deps_v052_ready' ]]; then
        python -m pip install -e '${PROJECT_DIR}[ml]'
        touch '${VENV}/.cp_forecast_deps_v052_ready'
    else
        echo 'Reusing the existing CP-202611 forecasting environment.'
    fi
    python -m pip check || true
"

echo
echo "===== Container CUDA and dependency preflight ====="
SINGULARITYENV_LD_LIBRARY_PATH="/host_nvidia_lib:/usr/local/cuda/lib64" \
singularity exec --nv \
    --bind "${DRIVER_LIB}:/host_nvidia_lib" \
    "${IMAGE}" \
    "${VENV}/bin/python" - <<'PYCODE'
import importlib
import torch

required = (
    'numpy',
    'pandas',
    'lightning',
    'pytorch_forecasting',
    'xgboost',
    'sklearn',
    'onnx',
    'onnxruntime',
    'onnxscript',
    'onnxconverter_common',
    'matplotlib',
    'pyarrow',
)

for name in required:
    module = importlib.import_module(name)
    version = getattr(module, "__version__", "OK")
    print(f"{name}: {version}")

print("torch:", torch.__version__)
print("torch CUDA build:", torch.version.cuda)
print("CUDA available:", torch.cuda.is_available())
print("visible GPU count:", torch.cuda.device_count())

assert torch.cuda.is_available(), "CUDA is not available inside Singularity"
assert torch.cuda.device_count() >= 1, "No A100 GPU is visible"

for index in range(torch.cuda.device_count()):
    print(
        "GPU", index, ":",
        torch.cuda.get_device_name(index),
        "capability:", torch.cuda.get_device_capability(index)
    )
    x = torch.randn(
        (2048, 2048),
        device=f"cuda:{index}",
        dtype=torch.bfloat16,
    )
    _ = x @ x
    torch.cuda.synchronize(index)
    print(f"GPU {index}: BF16 matrix multiplication OK")
PYCODE

ALLOCATED_GPUS=${CUDA_VISIBLE_DEVICES:-0}
IFS=',' read -r -a GPU_IDS <<< "${ALLOCATED_GPUS}"
if [[ ${#GPU_IDS[@]} -lt 1 ]]; then
    echo "ERROR: expected one entry in CUDA_VISIBLE_DEVICES, got: ${ALLOCATED_GPUS}" >&2
    exit 3
fi

run_seed() {
    local seed=$1
    local assigned_gpu=$2
    local cpu_threads=$3
    local seed_dir=${RUN_ROOT}/seed${seed}
    local launcher_log=${RUN_ROOT}/seed${seed}_launcher.log

    # Keep Matplotlib caches inside the unified experiment directory.
    mkdir -p "${seed_dir}/.matplotlib"

    echo "Launching seed ${seed} on allocated GPU ${assigned_gpu} with ${cpu_threads} CPU threads"
    CUDA_VISIBLE_DEVICES="${assigned_gpu}" \
    SINGULARITYENV_CUDA_VISIBLE_DEVICES="${assigned_gpu}" \
    singularity exec --nv --bind "${DRIVER_LIB}:/host_nvidia_lib" "${IMAGE}" bash -lc "
        set -euo pipefail
        export LD_LIBRARY_PATH=${DRIVER_LIB}:\${LD_LIBRARY_PATH:-}
        export OMP_NUM_THREADS=${cpu_threads}
        export MKL_NUM_THREADS=${cpu_threads}
        export OPENBLAS_NUM_THREADS=${cpu_threads}
        export NUMEXPR_NUM_THREADS=${cpu_threads}
        export MPLCONFIGDIR='${seed_dir}/.matplotlib'
        source '${VENV}/bin/activate'
        cd '${PROJECT_DIR}'
        python scripts/benchmark_forecasters.py \
          --data-mode circular_longest \
          --models persistence,seasonal,xgboost,tcn,tft \
          --tcn-epochs 100 \
          --tft-epochs 100 \
          --xgb-estimators 250 \
          --tcn-ensemble-seeds 42,43,44 \
          --tcn-weight-decay 0.0001 \
          --tcn-scheduler plateau \
          --xgb-ablation \
          --tft-grid \
          --tft-hidden-sizes 32,64 \
          --tft-lstm-layers 1,2 \
          --tft-dropouts 0.2,0.3 \
          --tft-weight-decay 0.0001 \
          --heating-gate \
          --conformal \
          --nominal-coverage 0.8 \
          --expected-test-windows 13 \
          --device cuda \
          --gpu-id 0 \
          --tft-devices 0 \
          --precision bf16-mixed \
          --cpu-threads ${cpu_threads} \
          --xgb-horizon-jobs 8 \
          --num-workers 4 \
          --tcn-batch-size 256 \
          --tft-batch-size 256 \
          --stride 48 \
          --weather-mode oracle \
          --seed ${seed} \
          --output-dir '${seed_dir}' \
          --log-level INFO
    " 2>&1 | tee "${launcher_log}"
}

echo
echo "===== Formal experiments: three seeds sequentially on one A100 ====="
run_seed 42 "${GPU_IDS[0]}" 16
run_seed 43 "${GPU_IDS[0]}" 16
run_seed 44 "${GPU_IDS[0]}" 16

echo
echo "===== Before / after comparison ====="
if [[ ! -d "${BASELINE_ROOT}" ]]; then
    echo "ERROR: baseline run not found: ${BASELINE_ROOT}" >&2
    exit 4
fi
singularity exec --nv --bind "${DRIVER_LIB}:/host_nvidia_lib" "${IMAGE}" bash -lc "
    set -euo pipefail
    export LD_LIBRARY_PATH=${DRIVER_LIB}:\${LD_LIBRARY_PATH:-}
    source '${VENV}/bin/activate'
    cd '${PROJECT_DIR}'
    python scripts/compare_forecast_runs.py \
      --before-root '${BASELINE_ROOT}' \
      --after-root '${RUN_ROOT}' \
      --output-dir '${RUN_ROOT}/before_after' \
      --before-model xgbplustcn_ensemble \
      --after-model xgbplustcn_improved \
      --seeds 42,43,44
"

echo
echo "===== All experiments completed ====="
echo "End: $(date --iso-8601=seconds)"
echo "Results: ${RUN_ROOT}"
find "${RUN_ROOT}" -maxdepth 3 -type f | sort
