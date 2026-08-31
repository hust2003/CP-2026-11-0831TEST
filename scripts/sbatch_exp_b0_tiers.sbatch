#!/bin/bash
#SBATCH --job-name=b0_tiers
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=03:00:00
#SBATCH --output=logs/b0_tiers_%j.out
#SBATCH --error=logs/b0_tiers_%j.err

set -euo pipefail
# SLURM spool 陷阱：sbatch 脚本被复制到 /var/spool/slurm/ 执行，须 cd 回提交目录
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# 批次 0：三档虚拟场景生成 + 投资 LP 可行性校验（north 需 compose medium
# 基座 ~80k 栋，首次 ~20-40min；verify-lp 每档一次投资 LP）。
uv sync --all-groups
uv run python scripts/virtual_scenario_gen.py tier --verify-lp --timeout 1800

echo "[$(date)] DONE b0_tiers"
