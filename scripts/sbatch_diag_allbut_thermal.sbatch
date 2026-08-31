#!/bin/bash
#SBATCH --job-name=diag_allbut
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/diag_allbut_%A.out
#SBATCH --error=logs/diag_allbut_%A.err

# op 全季一次性删全部可删约束（保留 thermal_balance/pipe_peak_flow）——定位 C2 vs 业务组
set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START diag all-but-thermal on $(hostname)"
mkdir -p logs
PYTHONPATH=. uv run python scripts/diag_op_allbut_thermal.py
echo "[$(date)] DONE"
