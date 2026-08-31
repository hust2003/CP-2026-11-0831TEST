#!/bin/bash
#SBATCH --job-name=s9_screening
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=06:00:00
#SBATCH --output=logs/s9_screening_%A_%a.out
#SBATCH --error=logs/s9_screening_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# S9-screening 技术组合遍历（赛题 L19）——虚拟档三档，每档一个数组单元。
# 网格设计（控制计算量，每档 4-8 变体 × ε-约束 Pareto n=15；2026-08-16 修正）：
#   north（7 源，存量转型）     {water_source_hp, air_source_hp, solar_thermal} → 8 变体
#   smallcity（4 源，存量转型） {coal_chp, biomass_boiler}                      → 4 变体
#   south（4 源，新建）         {coal_chp, air_source_hp}                       → 4 变体
# 修正依据：north/smallcity 为 existing_first 存量档（zone 级既有 coal_chp/
# gas_boiler 容量）——关闭带既有容量的技术会显式 ValueError（存量不可退出），
# 变体维度只取无既有容量的新建技术；south 无既有容量，任意开关只影响新建。
# 每变体 ~17 次投资 LP 级求解（1 emission + 1 cost + n ε + 峰值日下限），
# SLURM 节点实测 ~1-3s/次 → north ~10min、smallcity/south ~5min。
# 输出: data/derived/experiments/screening_{tier}/result.json + meta.json

TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
case "${tier}" in
  virtual-north-001)
    variants='{"water_source_hp": ["on","off"], "air_source_hp": ["on","off"], "solar_thermal": ["on","off"]}'
    ;;
  virtual-smallcity-001)
    variants='{"coal_chp": ["on","off"], "biomass_boiler": ["on","off"]}'
    ;;
  virtual-south-001)
    variants='{"coal_chp": ["on","off"], "air_source_hp": ["on","off"]}'
    ;;
  *)
    echo "unknown tier ${tier}" >&2
    exit 1
    ;;
esac

uv sync --all-groups
uv run python -m orchestration.experiments.screening_compare \
    --scenario "${tier}" \
    --variants "${variants}" \
    --n-pareto 15 \
    --op-timeout 1200
