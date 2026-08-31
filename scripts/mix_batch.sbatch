#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --output=logs/s9_mix_%A_%a.out
#SBATCH --error=logs/s9_mix_%A_%a.err

# S9 技术组合批量求解——SLURM 数组作业（每单元 = 1 组合 × 7 点 ε 网格）。
# 数组大小/并发/墙钟由 scripts/mix_submit.sh 依场景声明（本文件不含
# --array/--time——launcher 提交时覆盖）。
#
# 场景级预算（用户 CLAUDE.md 硬约束：大规模计算走 SLURM）：
#   virtual-small-001: 42 组合 × 7 点 × ~30s ≈ 2.5 core-hours；%8 并发 ~35min 墙钟
#   xian-001:          42 组合 × 7 点 × ~250s ≈ 20 core-hours；%6 并发 ~3.5h 墙钟

SCENARIO="${1:?usage: sbatch scripts/mix_batch.sbatch <scenario_id>}"
echo "[$(date)] START S9 mix $SLURM_ARRAY_TASK_ID — $SCENARIO"
echo "Node: $(hostname), CPUs: $SLURM_CPUS_PER_TASK"

mkdir -p logs

uv run python scripts/mix_batch.py \
    --scenario "$SCENARIO" \
    --only-mix "$SLURM_ARRAY_TASK_ID" \
    --solver-timeout-s 900

echo "[$(date)] END (exit $?)"
