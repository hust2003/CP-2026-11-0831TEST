#!/bin/bash

#SBATCH --job-name=cp_forecast
#SBATCH --partition=iirmas-gpu
#SBATCH --qos=iirmas-gpu
#SBATCH --comment=public_cluster
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --gres=gpu:a100:1
#SBATCH --time=1-00:00:00
#SBATCH --chdir=/home/ud202670025/CP-202611-upgraded-deep-learning/cp-202611
#SBATCH --output=/home/ud202670025/CP-202611-upgraded-deep-learning/cp-202611/slurm-forecast-%j.out
#SBATCH --error=/home/ud202670025/CP-202611-upgraded-deep-learning/cp-202611/slurm-forecast-%j.err


# ============================================================
# 1. Basic environment
# ============================================================

export PS1=""
source ~/.bashrc

# The default Singularity 3.5.0 cannot correctly open this SIF
# on the current cluster. Use the tested Singularity 3.8.7.
module load app/singularity/3.8.7

set -euo pipefail


# ============================================================
# 2. Paths
# ============================================================

PROJECT_ROOT=/home/ud202670025/CP-202611-upgraded-deep-learning
PROJECT_DIR=${PROJECT_ROOT}/cp-202611

IMAGE=/home/ud202670025/containers/verl_vllm017_latest.sif

# Host NVIDIA 550.54.14 driver libraries.
# This explicit bind has already been verified to make CUDA
# visible inside the Singularity container.
DRIVER_LIB=/opt/app/nvidia/550.54.14/lib
CONTAINER_DRIVER_LIB=/host_nvidia_lib

# Persistent Python environment built using the container's
# Python 3.12 and system packages.
VENV=/home/ud202670025/.venvs/cp202611-forecast-v052

# Each Slurm job gets its own experiment output directory.
RUN_ROOT=${PROJECT_DIR}/artifacts/forecast_benchmark/slurm_${SLURM_JOB_ID}


# ============================================================
# 3. Prepare directories
# ============================================================

mkdir -p "${RUN_ROOT}"
mkdir -p "$(dirname "${VENV}")"


# ============================================================
# 4. Check required paths
# ============================================================

for required_path in \
    "${PROJECT_DIR}" \
    "${IMAGE}" \
    "${DRIVER_LIB}"
do
    if [[ ! -e "${required_path}" ]]; then
        echo "ERROR: required path does not exist: ${required_path}" >&2
        exit 2
    fi
done


if ! command -v singularity >/dev/null 2>&1; then
    echo "ERROR: singularity is not available in PATH" >&2
    exit 2
fi


# ============================================================
# 5. Environment variables
# ============================================================

# Critical for this cluster:
# expose the manually bound NVIDIA driver libraries inside
# the container, while keeping the container CUDA runtime.
export SINGULARITYENV_LD_LIBRARY_PATH="${CONTAINER_DRIVER_LIB}:/usr/local/cuda/lib64"

export OMP_NUM_THREADS=16
export MKL_NUM_THREADS=16
export OPENBLAS_NUM_THREADS=16
export NUMEXPR_NUM_THREADS=16

export TOKENIZERS_PARALLELISM=false
export SINGULARITYENV_TOKENIZERS_PARALLELISM=false

export PYTHONUNBUFFERED=1
export SINGULARITYENV_PYTHONUNBUFFERED=1
export SINGULARITYENV_PYTHONPATH="${PROJECT_DIR}:${PYTHONPATH:-}"


# ============================================================
# 6. Job information
# ============================================================

echo "============================================================"
echo "===== Job information ====="
echo "============================================================"

echo "Job ID: ${SLURM_JOB_ID}"
echo "Host: $(hostname)"
echo "Start: $(date --iso-8601=seconds)"

echo "Project: ${PROJECT_DIR}"
echo "Image: ${IMAGE}"
echo "Venv: ${VENV}"
echo "Output: ${RUN_ROOT}"

echo "CUDA_VISIBLE_DEVICES: ${CUDA_VISIBLE_DEVICES:-<unset>}"
echo "SLURM_CPUS_PER_TASK: ${SLURM_CPUS_PER_TASK:-<unset>}"
echo "SLURM_GPUS_ON_NODE: ${SLURM_GPUS_ON_NODE:-<unset>}"

echo
echo "Singularity:"
which singularity
singularity --version


# ============================================================
# 7. Host GPU check
# ============================================================

echo
echo "============================================================"
echo "===== Host NVIDIA status ====="
echo "============================================================"

nvidia-smi


# ============================================================
# 8. Persistent Python environment
# ============================================================

echo
echo "============================================================"
echo "===== Persistent Python environment ====="
echo "============================================================"

singularity exec \
    --nv \
    --bind "${DRIVER_LIB}:${CONTAINER_DRIVER_LIB}" \
    "${IMAGE}" \
    bash -lc "
        set -euo pipefail

        if [[ ! -x '${VENV}/bin/python' ]]; then
            echo 'Creating Python virtual environment: ${VENV}'
            python -m venv --system-site-packages --without-pip '${VENV}'
        else
            echo 'Existing Python virtual environment found.'
        fi

        source '${VENV}/bin/activate'

        if [[ ! -f '${VENV}/.cp_forecast_deps_v052_ready' ]]; then
            echo 'Installing CP-202611 forecasting dependencies...'

            python -m pip install \
                'numpy>=1.26,<2.3' \
                'pandas>=2' \
                'pyarrow>=24.0.0' \
                'scipy>=1.15' \
                'scikit-learn>=1.6' \
                'xgboost>=2.1' \
                'matplotlib>=3.9' \
                'lightning' \
                'pytorch-forecasting>=1.1.0' \
                'onnx>=1.18.0' \
                'onnxruntime>=1.27.0' \
                'onnxscript>=0.7.1' \
                'onnxconverter_common>=0.15'

            touch '${VENV}/.cp_forecast_deps_v052_ready'
        else
            echo 'Reusing the existing CP-202611 forecasting environment.'
        fi

        echo
        echo 'Python:'
        python --version

        echo
        echo 'Pip dependency check:'
        python -m pip check || true
    "


# ============================================================
# 9. CUDA + package preflight
# ============================================================

echo
echo "============================================================"
echo "===== Container CUDA and dependency preflight ====="
echo "============================================================"

singularity exec \
    --nv \
    --bind "${DRIVER_LIB}:${CONTAINER_DRIVER_LIB}" \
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

print('===== Python dependencies =====')

for name in required:
    module = importlib.import_module(name)
    version = getattr(module, '__version__', 'OK')
    print('{}: {}'.format(name, version))

print()
print('===== PyTorch / CUDA =====')

print('torch:', torch.__version__)
print('torch CUDA build:', torch.version.cuda)
print('CUDA available:', torch.cuda.is_available())
print('visible GPU count:', torch.cuda.device_count())

assert torch.cuda.is_available(), 'CUDA is not available inside Singularity'
assert torch.cuda.device_count() >= 1, 'No A100 GPU is visible'

for index in range(torch.cuda.device_count()):
    print(
        'GPU',
        index,
        ':',
        torch.cuda.get_device_name(index),
        'capability:',
        torch.cuda.get_device_capability(index),
    )

    with torch.cuda.device(index):
        x = torch.randn(
            (2048, 2048),
            device='cuda:{}'.format(index),
            dtype=torch.bfloat16,
        )
        _ = x @ x
        torch.cuda.synchronize(index)

        print(
            'GPU {}: BF16 matrix multiplication OK'.format(index)
        )

PYCODE

# ============================================================
# 10. Determine Slurm allocated GPU
# ============================================================

ALLOCATED_GPUS=${CUDA_VISIBLE_DEVICES:-0}

IFS=',' read -r -a GPU_IDS <<< "${ALLOCATED_GPUS}"


if [[ ${#GPU_IDS[@]} -lt 1 ]]; then

    echo "ERROR: expected at least one GPU entry in CUDA_VISIBLE_DEVICES." >&2
    echo "CUDA_VISIBLE_DEVICES=${ALLOCATED_GPUS}" >&2

    exit 3
fi


echo
echo "Allocated GPU identifier: ${GPU_IDS[0]}"


# ============================================================
# 11. Function for one random seed
# ============================================================

run_seed() {

    local seed=$1
    local assigned_gpu=$2
    local cpu_threads=$3

    local seed_dir=${RUN_ROOT}/seed${seed}
    local launcher_log=${RUN_ROOT}/seed${seed}_launcher.log

    mkdir -p "${seed_dir}"
    mkdir -p "${seed_dir}/.matplotlib"


    echo
    echo "============================================================"
    echo "===== Starting seed ${seed} ====="
    echo "============================================================"

    echo "Seed: ${seed}"
    echo "Allocated GPU: ${assigned_gpu}"
    echo "CPU threads: ${cpu_threads}"
    echo "Output directory: ${seed_dir}"
    echo "Start time: $(date --iso-8601=seconds)"


    CUDA_VISIBLE_DEVICES="${assigned_gpu}" \
    SINGULARITYENV_CUDA_VISIBLE_DEVICES="${assigned_gpu}" \
    singularity exec \
        --nv \
        --bind "${DRIVER_LIB}:${CONTAINER_DRIVER_LIB}" \
        "${IMAGE}" \
        bash -lc "

            set -euo pipefail

            export OMP_NUM_THREADS=${cpu_threads}
            export MKL_NUM_THREADS=${cpu_threads}
            export OPENBLAS_NUM_THREADS=${cpu_threads}
            export NUMEXPR_NUM_THREADS=${cpu_threads}

            export TOKENIZERS_PARALLELISM=false
            export MPLCONFIGDIR='${seed_dir}/.matplotlib'

            source '${VENV}/bin/activate'

            cd '${PROJECT_DIR}'


            echo '===== Runtime GPU check ====='

            python - <<'PY'
import torch

print('CUDA available:', torch.cuda.is_available())
print('GPU count:', torch.cuda.device_count())

assert torch.cuda.is_available()
assert torch.cuda.device_count() >= 1

print('GPU 0:', torch.cuda.get_device_name(0))
PY


            echo
            echo '===== Forecast benchmark ====='


            python scripts/benchmark_forecasters.py \
                --data-mode circular_longest \
                --models persistence,seasonal,xgboost,tcn,tft \
                --tcn-epochs 100 \
                --tft-epochs 100 \
                --xgb-estimators 250 \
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


    echo
    echo "Seed ${seed} completed."
    echo "End time: $(date --iso-8601=seconds)"
}


# ============================================================
# 12. Formal experiments
# ============================================================

echo
echo "============================================================"
echo "===== Formal experiments ====="
echo "===== 3 seeds sequentially on 1 A100 ====="
echo "============================================================"


run_seed 42 "${GPU_IDS[0]}" 16

run_seed 43 "${GPU_IDS[0]}" 16

run_seed 44 "${GPU_IDS[0]}" 16


# ============================================================
# 13. Finish
# ============================================================

echo
echo "============================================================"
echo "===== All experiments completed successfully ====="
echo "============================================================"

echo "End: $(date --iso-8601=seconds)"
echo "Results: ${RUN_ROOT}"

echo
echo "===== Generated files ====="

find "${RUN_ROOT}" \
    -maxdepth 3 \
    -type f \
    | sort