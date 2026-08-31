#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=02:00:00
#SBATCH --output=logs/r1_jinan_%j.out
#SBATCH --error=logs/r1_jinan_%j.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs
PYTHONPATH=. uv run python -m orchestration.experiments.run_r1_end_to_end --scenario jinan-small-city-001 --k 6
echo "[$(date)] DONE R1 jinan"
