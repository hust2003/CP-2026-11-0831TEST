#!/bin/bash
#SBATCH --job-name=b2_sens
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_sens_%A_%a.out
#SBATCH --error=logs/b2_sens_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-2 灵敏度 Tornado：全量 21 点（基线 + 20 扰动）串行于单作业——
# 虚拟档单次投资 LP ~100s，全网格 ~35min，单作业 4h 内可完成。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.sensitivity_sweep --scenario "${tier}"
