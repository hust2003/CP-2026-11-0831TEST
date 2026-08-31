#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/b2_legacy_54_%A.out
#SBATCH --error=logs/b2_legacy_54_%A.err

set -euo pipefail

# SLURM spool 陷阱：sbatch 脚本被复制到 /var/spool/slurm/ 执行，须 cd 回提交目录
cd "${SLURM_SUBMIT_DIR}"

# B2 54-zone 增量 IRR 复测——xian-54-001（改造）vs xian-legacy-54-001（do-nothing 基线）。
# 投资 LP 用 K=5 典型日（54-zone K12 曾超 900s 超时；K5 为已验证预算，S9 42/42 optimal）。
# 用法：sbatch scripts/sbatch_b2_legacy_54.sbatch

echo "[$(date)] START B2-54 on $(hostname)"
mkdir -p logs

PYTHONPATH=. uv run python scripts/b2_legacy_baseline_verify.py \
  --scenarios xian-54-001 xian-legacy-54-001 \
  --out data/derived/b2_incremental_verify_54.json \
  --n-typical-days 5

echo "[$(date)] DONE B2-54"
