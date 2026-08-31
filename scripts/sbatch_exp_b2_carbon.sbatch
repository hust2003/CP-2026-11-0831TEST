#!/bin/bash
#SBATCH --job-name=b2_carbon
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=16
#SBATCH --array=0-3
#SBATCH --time=08:00:00
#SBATCH --output=logs/b2_carbon_%A_%a.out
#SBATCH --error=logs/b2_carbon_%A_%a.err

set -euo pipefail
cd "${SLURM_SUBMIT_DIR}"
mkdir -p logs

# 碳价敏感性 sweep（experiment="carbon-sweep"）：每作业一场景，串行 3 碳价
# （80/200/500 元/tCO2）。每碳价 = 深拷贝场景改 economic.carbon_price_CNY_per_tCO2
# → 投资 LP（solve_investment I-1）→ 全季运行 LP（run_operation_pipeline 注入
# 容量）→ 指标（排放 emission_expr 实测/分源占比/储热充放/SOC 摆幅）。
# 数组 4 档：north-waste 主目标（余热 500MW + 跨季储热 250GWh）+ 三档对照。
# 每作业输出 experiments/carbon_{tier}/result.json（场景独立，并行无竞态）。
TIERS=(virtual-north-waste-001 virtual-north-001 virtual-smallcity-001 virtual-south-001)
tier="${TIERS[${SLURM_ARRAY_TASK_ID}]}"
uv sync --all-groups
uv run python -m orchestration.experiments.carbon_sweep \
  --scenario "${tier}" --prices 80 200 500 --k 12
echo "[$(date)] DONE carbon sweep ${tier}"
