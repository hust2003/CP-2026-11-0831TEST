#!/bin/bash
#SBATCH --job-name=b2_exergy
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_exergy_%A_%a.out
#SBATCH --error=logs/b2_exergy_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-4 C14 级联开关 + exergy 记账（开/关各 1 次投资 + 1 次全季运行 LP）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.exergy_compare --scenario "${tier}" --k 12
