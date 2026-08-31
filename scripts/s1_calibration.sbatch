#!/bin/bash
#SBATCH --job-name=s4_calibration
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
# 内存：SLURM 节点 RealMemory 配置异常（RealMemory=1）无法满足 --mem；
# 物理内存 377G 由 --array=...%2（最多 2 格并行）兜底，HiGHS 内存预算
# 语义按 spec v2 §3.2 P2 钉死（time_limit=7200s / 64GB 语义，超限记录）。
#SBATCH --time=24:00:00
#SBATCH --array=0-5%2
#SBATCH --output=logs/s4_calibration_%j_%a.out
#SBATCH --error=logs/s4_calibration_%j_%a.err

# S4 收口 — 54/100-zone 剩余 6 格重跑（spec v2 §3.1）。
# - 首轮 12 格（job 3427）中 13-zone/virtual-small 9 格已完成（1800s 预算
#   实测 4-172s）；54/100-zone 6 格因场景 id 笔误（xian-054-001）SKIPPED
#   + 大 zone 投资 LP 实测 ≥4174s 超 1800s 预算（cap 校验记录）——本轮
#   修正场景 id（xian-54-001）并放宽 solver timeout 至 7200s。
# - 每格预算：投资 LP（K 典型日，≤7200s）+ 操作 LP（全季 3648h，≤7200s）
#   + MPC 24 步 + Hardy-Cross（K=12 定径再解投资 LP，≤7200s，同透传）；
#   最坏单格 ~4h（100-zone K9），6 格 %2 并行 3 波 → ~12h，
#   sbatch --time=24:00:00 兜底（partition TIMELIMIT=infinite）。
# - 前置：xian-54-001 / xian-100-001 场景已生成（job 3441，
#   scripts/sbatch_s4_prepare_scenarios.sbatch）；未就绪格由 run_cell
#   写 SKIPPED JSON 不抛异常。
# - 调试单格（virtual-small）可直跑：uv run python scripts/s1_calibration_grid.py \
#     --run virtual-small-001-k3 --timeout 600

CELLS=(
  xian-54-001-k3 xian-54-001-k5 xian-54-001-k9
  xian-100-001-k3 xian-100-001-k5 xian-100-001-k9
)
CELL=${CELLS[$SLURM_ARRAY_TASK_ID]}

echo "[$(date)] START s4 cell=$CELL (task $SLURM_ARRAY_TASK_ID/5, node $(hostname))"
mkdir -p logs data/derived/s4_calibration

uv run python scripts/s1_calibration_grid.py \
  --run "$CELL" --timeout 7200 --out-dir data/derived/s4_calibration

echo "[$(date)] END s4 cell=$CELL (exit $?)"
