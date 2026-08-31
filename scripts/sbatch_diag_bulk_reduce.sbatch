#!/bin/bash
#SBATCH --job-name=diag_bulk_red
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/diag_bulk_red_%A.out
#SBATCH --error=logs/diag_bulk_red_%A.err

# op 全季批量约束组消减——一次删 13 组定位根因（9 组单删全排除后）
set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START diag bulk reduce on $(hostname)"
mkdir -p logs
PYTHONPATH=. uv run python scripts/diag_op_bulk_reduce.py
echo "[$(date)] DONE"
