#!/bin/bash
#SBATCH --job-name=b2_endtoend
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_endtoend_%A_%a.out
#SBATCH --error=logs/b2_endtoend_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P0-1 三档端到端（投资 LP → 全季运行 LP → S2 契约 JSON）。
# K 取批次 1 P0-2 结论（预期 12；偏离时提交前改此行）。
K=12
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.run_r1_end_to_end --scenario "${tier}" --k "${K}"
