#!/bin/bash
#SBATCH --job-name=diag_simplex
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/diag_simplex_%A.out
#SBATCH --error=logs/diag_simplex_%A.err

# 54-zone op 全季 simplex 重解——判别 ipm 数值误判 vs 真 infeasible
set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START diag simplex on $(hostname)"
mkdir -p logs
PYTHONPATH=. uv run python scripts/diag_op_simplex.py
echo "[$(date)] DONE"
