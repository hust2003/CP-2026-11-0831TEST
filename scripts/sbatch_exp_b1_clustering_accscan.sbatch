#!/bin/bash
#SBATCH --job-name=b1_cluster_acc
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-2
#SBATCH --time=04:00:00
#SBATCH --output=logs/b1_cluster_acc_%A_%a.out
#SBATCH --error=logs/b1_cluster_acc_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# P0-2 精度损失 K 扫描补测（修复后口径）：accuracy-k = 18/24。
# 输出文件同名（clustering_compare_{tier}.json）——每轮跑完立即拷贝到
# clustering_compare_{tier}_acc{k}.json 保留，主网格产物由外部编排恢复。
TIERS=(virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
for acc_k in 18 24; do
  uv run python scripts/clustering_compare.py --scenario "${tier}" --k 12 --accuracy-k "${acc_k}"
  cp "data/derived/clustering_compare_${tier}.json" \
     "data/derived/clustering_compare_${tier}_acc${acc_k}.json"
done
