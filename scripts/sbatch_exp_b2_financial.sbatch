#!/bin/bash
#SBATCH --job-name=b2_financial
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_financial_%A_%a.out
#SBATCH --error=logs/b2_financial_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# B2 口径扩展：改造 vs do-nothing 增量财务（IRR/NPV/回收期/减排量%）。
# 消费既有投资解（results/investment_{id}.json）+ 全季运行 LP；
# do-nothing = 既有源逐时逐区 merit-order 满发直接计算。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.financial_compare --scenario "${tier}" --k 12
