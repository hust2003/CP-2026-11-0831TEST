#!/bin/bash
#SBATCH --job-name=verify_wuhan_cal
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/verify_wuhan_cal_%A.out
#SBATCH --error=logs/verify_wuhan_cal_%A.err

set -euo pipefail

# 2026-08-14 制冷闭环验收链（阶段 2+3 校准后）：
#   1/2 投资 LP 重生成——校准需求（通风×0.4 + 朝向分解）+ 峰值制冷周 168h
#       进典型日链（_extend_with_summer_periods 阶段 3）→ 新溴化锂容量
#   2/2 168h 制冷闭环验证（_diag_verify.py）——MPC LP 逐步 + sim 观测，
#       判据：168/168 步 optimal + T_indoor_cooling_mean 在舒适带内
# 预计：投资 LP ~30min（54-zone 288h 链）+ 闭环 ~30min（上次 1949s 为
# step-0 不可行含投资重解；钳 0 + 校准后应更快）

cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

echo "[$(date)] 1/2 投资 LP 重生成（校准需求 + 峰值制冷周链）"
PYTHONPATH=. uv run --active python - <<'EOF'
from pathlib import Path

from orchestration.core.pipeline import stage_investment

stage = stage_investment(
    "wuhan-001", Path("data/derived/wuhan-001/scenario.json")
)
print("investment stage:", stage.status, stage.message or "", stage.artifacts)
if stage.status != "ok":
    raise SystemExit(f"investment stage failed: {stage.message}")
EOF

echo "[$(date)] 2/2 168h 制冷闭环验证"
PYTHONPATH=. uv run --active python scripts/_diag_verify.py

echo "[$(date)] DONE"
