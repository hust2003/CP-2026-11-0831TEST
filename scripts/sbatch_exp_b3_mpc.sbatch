#!/bin/bash
#SBATCH --job-name=b3_mpc
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-3
#SBATCH --time=02:00:00
#SBATCH --output=logs/b3_mpc_%A_%a.out
#SBATCH --error=logs/b3_mpc_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P1-1 NN+ProjLP vs LP MPC（48h 闭环，双模式）。依赖批次 2 投资解已物化
# （results/investment_{id}.json——否则闭环惰性自解，口径漂移）。
# --out 直落每城文件（A2：消除写→cp 两步并发覆盖竞态——固定文件名
# mpc_compare.json 被数组并发写时，成员拷贝可能读到别的城市的半成品）。
# NN 口径（2026-08-16 重训后）：模型由 scripts/retrain_mpc_domain.py 用
# 修复后虚拟档数据训练（TFT est_load 域内口径 + ResMLP LP-rollout BC）；
# 投影 LP 带投资解容量钳制 + 带外观测不恶化（恒可行）——NN 模式不再
# 静默回退 _step_lp。wuhan 档（数组 3）LP 模式在重负载/漂移态下可能
# step-17 求解不可行（既有 LP-sim 漂移）——重试后仍失败时以同代码早先
# 3976 运行为 LP 参照（见 mpc_compare_wuhan-001.json note）。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001 wuhan-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.mpc_mode_compare --city "${tier}" \
  --out "data/derived/mpc_compare_${tier}.json"
echo "[$(date)] DONE b3_mpc ${tier}"
