#!/bin/bash
#SBATCH --job-name=diag_full_red
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/diag_full_red_%A.out
#SBATCH --error=logs/diag_full_red_%A.err

# op 全季（无 vel_cap）约束组消减——定位 infeasible 根因（54-zone 诊断）
# runner: scripts/diag_op_fullseason_reduce.py [groups...]
set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START diag full-season reduce on $(hostname)"
mkdir -p logs
PYTHONPATH=. uv run python scripts/diag_op_fullseason_reduce.py storage_dynamics legacy_network ramp comfort
echo "[$(date)] DONE"
