#!/bin/bash
#SBATCH --job-name=e2e_north_waste
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=08:00:00
#SBATCH --output=logs/e2e_north_waste_%j.out
#SBATCH --error=logs/e2e_north_waste_%j.err
set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# north-waste 端到端（2026-08-16）：投资 LP → 全季运行 LP → S2 契约 JSON。
# K=12 与 virtual-north-001 既有端到端同口径（north-001 typical_days 12 日，
# 同 LP 代码——fix(benchmark) 仅动 benchmark 脚本，LP 零改动）。
uv sync --all-groups
git rev-parse HEAD
uv run python -m orchestration.experiments.run_r1_end_to_end \
  --scenario virtual-north-waste-001 --k 12
echo "[$(date)] DONE e2e_north_waste"
