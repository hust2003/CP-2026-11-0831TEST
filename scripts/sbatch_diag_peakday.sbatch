#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=02:00:00
#SBATCH --output=logs/diag_peakday_%j.out
#SBATCH --error=logs/diag_peakday_%j.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs
PYTHONPATH=. uv run python scripts/diag_peakday_aux.py --scenario xian-54-001 --k 5
