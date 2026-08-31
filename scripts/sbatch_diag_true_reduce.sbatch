#!/bin/bash
#SBATCH --job-name=diag_true_red
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/diag_true_red_%A.out
#SBATCH --error=logs/diag_true_red_%A.err

# op 全季真消减（真实组件名）——all_except_thermal：删 capacity/cascade/
# comfort/ramp/storage/supply_temp/carbon_capture/electric_balance/pipe_flow
set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
echo "[$(date)] START diag true reduce on $(hostname)"
mkdir -p logs
PYTHONPATH=. uv run python scripts/diag_op_true_reduce.py all_except_thermal
echo "[$(date)] DONE"
