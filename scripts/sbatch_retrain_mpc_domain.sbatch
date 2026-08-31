#!/bin/bash
#SBATCH --job-name=retrain_mpc
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --time=04:00:00
#SBATCH --output=logs/retrain_mpc_%j.out
#SBATCH --error=logs/retrain_mpc_%j.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# NN 域内化重训（域内化口径：TFT 目标=demand，encoder 输入=实测需求滚动窗口）。
# 修复 TFT ~2× 高估根因：此前 ONNX 用 est_load（温度代理，std≈36.6）训练，
# 与 demand 分布（std≈107.9）差 3 倍 → 虚拟场景退化为常数预测 → NN 过调度。
# 重训后用 demand 目标 → ONNX normalizer 拟合 demand 分布 → encoder 输入
# 与训练目标一致（配合 mpc.py _estimate_past_load 实测需求滚动窗口修复）。
#
# 输出：models/load_forecast.onnx + models/mpc_policy.onnx（gitignored）
#        data/derived/nn_retrain/（训练历史 + sanity）
uv sync --all-groups
uv run python scripts/retrain_mpc_domain.py \
  --tft-target demand \
  --tft-epochs 80 \
  --mpc-epochs 150 \
  --augment 3 \
  --windows-per-city 6
echo "[$(date)] DONE retrain_mpc_domain"
