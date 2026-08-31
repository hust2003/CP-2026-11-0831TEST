#!/bin/bash
#SBATCH --job-name=p15_traditional
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --array=0-2
#SBATCH --time=03:00:00
#SBATCH --output=logs/p15_traditional_%A_%a.out
#SBATCH --error=logs/p15_traditional_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-5 传统全流程方案对照——三档（A 格 merit-order + B 格全季运行 LP + 四格归因 + 统一口径 Pareto 对照）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
TIER=${TIERS[$SLURM_ARRAY_TASK_ID]}
uv sync --all-groups
uv run python -m orchestration.experiments.traditional_scheme --tier "${TIER}" --mode all
