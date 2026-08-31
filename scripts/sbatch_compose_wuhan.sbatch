#!/bin/bash
#SBATCH --job-name=compose_wuhan_cool
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/compose_wuhan_%A.out
#SBATCH --error=logs/compose_wuhan_%A.err

set -euo pipefail

# 2026-08-15 退化建筑清洗（consolidate_small_buildings）——武汉全量重 compose：
# footprint < 3 m² 噪声过滤 + 小/柱状建筑（<10 m² 或高宽比 >6）并入最近主建筑
# （治 zone 0 过冷 6.85°C 根因——病态建筑热容 ∝ footprint×height 极小）。
# 保留 0.1.46 起蓄冷字段 + building_stats zone 聚合。--seed 42 确定性重建。
# 预计 ~1.5h（OPTICS 86min 瓶颈，同西安）。

echo "[$(date)] START compose 武汉 (cooling + cold storage)"
echo "Node: $(hostname), CPUs: $SLURM_CPUS_PER_TASK"

uv run python -m composer compose 武汉 --force --seed 42

echo "[$(date)] END 武汉 (exit $?)"
