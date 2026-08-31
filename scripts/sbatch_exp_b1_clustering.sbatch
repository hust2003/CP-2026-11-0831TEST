#!/bin/bash
#SBATCH --job-name=b1_cluster
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b1_cluster_%A_%a.out
#SBATCH --error=logs/b1_cluster_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P0-2 k-medoids vs k-means（K 肘部 + 精度损失），三档并行（数组 0-2）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.clustering_compare --scenario "${tier}" --k 6 12 18 24
