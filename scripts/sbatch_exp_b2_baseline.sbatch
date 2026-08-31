#!/bin/bash
#SBATCH --job-name=b2_baseline
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_baseline_%A_%a.out
#SBATCH --error=logs/b2_baseline_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-3 LP vs merit-order 基准（同容量同需求）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.baseline_compare --scenario "${tier}" --k 12
