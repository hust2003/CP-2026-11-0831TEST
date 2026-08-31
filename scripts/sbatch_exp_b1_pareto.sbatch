#!/bin/bash
#SBATCH --job-name=b1_pareto
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=06:00:00
#SBATCH --output=logs/b1_pareto_%A_%a.out
#SBATCH --error=logs/b1_pareto_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P0-3 ε-约束 Pareto + 膝点（n=15 与实验组一致；ε 点超时按 1200s 截断，
# infeasible 点被 Pareto 过滤容忍——spec §10 风险行）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.pareto_sweep --scenario "${tier}" --n 15 --op-timeout 1200
