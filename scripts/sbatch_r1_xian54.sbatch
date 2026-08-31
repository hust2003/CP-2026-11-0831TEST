#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/r1_xian54_%j.out
#SBATCH --error=logs/r1_xian54_%j.err

set -euo pipefail

# SLURM spool 陷阱：sbatch 脚本被复制到 /var/spool/slurm/ 执行，须 cd 回提交目录
cd "${SLURM_SUBMIT_DIR}"

# R1 xian-54-001 端到端（投资 LP → 全季 op → S2 契约 JSON 落盘）。
# K5（与 b2/S9 同口径），全季 op 14000s 超时（实测 ~55min）。
# 用法：sbatch scripts/sbatch_r1_xian54.sbatch

mkdir -p logs

PYTHONPATH=. uv run python -m orchestration.experiments.run_r1_end_to_end --scenario xian-54-001 --k 5

echo "[$(date)] DONE R1 xian-54-001"
