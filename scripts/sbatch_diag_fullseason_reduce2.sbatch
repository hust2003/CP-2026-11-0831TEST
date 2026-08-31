#!/bin/bash
#SBATCH --job-name=diag_full_r2
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/diag_full_r2_%A.out
#SBATCH --error=logs/diag_full_r2_%A.err

# op 全季（无 vel_cap）第二轮约束组消减——supply_temp/cascade/capacity/tree
# （第一轮 storage/legacy/ramp/comfort 全排除；极端冷日 supply_temp 假设）
set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START diag round-2 on $(hostname)"
mkdir -p logs
PYTHONPATH=. uv run python scripts/diag_op_fullseason_reduce.py supply_temp cascade capacity tree
echo "[$(date)] DONE"
