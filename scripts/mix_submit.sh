#!/bin/bash
# S9 批量组合求解提交器——按场景声明数组大小/并发/墙钟预算后 sbatch。
#
# 用法:
#     bash scripts/mix_submit.sh virtual-small-001   # 全量 42 组合 × 7 点
#     bash scripts/mix_submit.sh xian-001             # 全量（后台，~20 core-hours）
#
# 场景级预算（实证 2026-08-05/06）：
#   virtual-small-001: 投资 LP ~25-30s → 42 × 7 × 30s ≈ 2.5 core-hours；%8 ~35min 墙钟
#   xian-001:          投资 LP ~250s    → 42 × 7 × 250s ≈ 20.4 core-hours；%6 ~3.5h 墙钟

set -euo pipefail
SCENARIO="${1:-virtual-small-001}"
cd "$(dirname "$0")/.."

N_MIXES=$(uv run python scripts/mix_batch.py --scenario "$SCENARIO" --print-n-mixes)
echo "[submit] $SCENARIO: $N_MIXES mixes"

case "$SCENARIO" in
  xian*)
    WALL="02:30:00"; CONC=6   # 7 点 × 900s 上限 + 管线开销
    ;;
  *)
    WALL="00:45:00"; CONC=8
    ;;
esac

mkdir -p logs
sbatch --job-name="s9_mix_${SCENARIO}" \
    --array="0-$((N_MIXES - 1))%${CONC}" \
    --time="$WALL" \
    scripts/mix_batch.sbatch "$SCENARIO"
