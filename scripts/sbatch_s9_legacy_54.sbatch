#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-41%7
#SBATCH --time=10:00:00
#SBATCH --output=logs/s9_legacy54_%A_%a.out
#SBATCH --error=logs/s9_legacy54_%A_%a.err

set -euo pipefail

# SLURM spool 陷阱：sbatch 脚本被复制到 /var/spool/slurm/ 执行，须 cd 回提交目录
cd "${SLURM_SUBMIT_DIR}"

# S9 42 组合全量枚举——54-zone legacy+ERA5 世界（Phase 2）。
# 数组单元 = 1 组合 × 7 点 ε 网格（K5，IPM threads=16，单 LP 超时 1200s）；
# 结果写入 data/composed/s9/xian-54-001-legacy/（存在即跳过，断点续跑安全）。
# 预算（Phase 1 门控实测：base 组合 7 LP ≈ 4820s；S9 §5 旧批 median 3708 s/组合）：
#   %7 并发 × 16 线程 ≈ 112 核；~10h 墙钟覆盖 ~60 组合-小时。
# 用法：sbatch scripts/sbatch_s9_legacy_54.sbatch

echo "[$(date)] START S9 legacy-54 mix $SLURM_ARRAY_TASK_ID"
echo "Node: $(hostname), CPUs: $SLURM_CPUS_PER_TASK"

mkdir -p logs

# 温度约束（I-1 治本）改变容量结构——2026-08-12 数字重跑链全量重算（--force）。
PYTHONPATH=. uv run python scripts/s9_mix_legacy_54.py --only-mix "$SLURM_ARRAY_TASK_ID" --force

echo "[$(date)] END S9 legacy-54 mix $SLURM_ARRAY_TASK_ID (exit $?)"
