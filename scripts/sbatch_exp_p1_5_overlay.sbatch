#!/bin/bash
#SBATCH --job-name=p15_overlay
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --array=0-2
#SBATCH --time=03:00:00
#SBATCH --output=logs/p15_overlay_%A_%a.out
#SBATCH --error=logs/p15_overlay_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-5 统一口径 Pareto 对照补跑（修复后代码：逐点状态/拆分记录）。
# cells 产物已在作业 4047/4050 生成——此处仅 overlay。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
TIER=${TIERS[$SLURM_ARRAY_TASK_ID]}
uv sync --all-groups
uv run python -m orchestration.experiments.traditional_scheme --tier "${TIER}" --mode overlay
