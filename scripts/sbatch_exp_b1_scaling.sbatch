#!/bin/bash
#SBATCH --job-name=b1_scaling
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=06:00:00
#SBATCH --output=logs/b1_scaling_%j.out
#SBATCH --error=logs/b1_scaling_%j.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P0-4 投资 LP vs MILP 尺度律：virtual-sweep-{N} 场景族自生成（solve_one 缺档
# 就地生成，compose 产物已就绪时幂等）。
uv sync --all-groups
uv run python -m orchestration.experiments.scaling_law_invest --n 5 10 15 20 30 50
