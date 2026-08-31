#!/bin/bash
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=03:00:00
#SBATCH --output=logs/b4_multi_seed_%A.out
#SBATCH --error=logs/b4_multi_seed_%A.err

# B4 跨 seed 命中率口径（S5 遗留 1）——5 个种子 × /validate 管线
# （投资 LP → 全季运行 LP → 2R1C 闭环 window=12h）。
# 每 seed ~15min（含全季运行 LP），5 seed ≈ 1.5h 墙钟。
# 用法：sbatch scripts/sbatch_b4_multi_seed.sbatch [scenario_id]

SCENARIO="${1:-xian-001}"
echo "[$(date)] START B4 multi-seed $SCENARIO on $(hostname)"

mkdir -p logs

uv run python scripts/b4_multi_seed_validate.py "$SCENARIO" 5

echo "[$(date)] DONE B4 $SCENARIO"
