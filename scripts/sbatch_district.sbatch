#!/bin/bash
#SBATCH --job-name=district
#SBATCH --output=logs/district_%A_%a.log
#SBATCH --error=logs/district_%A_%a.log
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=04:00:00
#SBATCH --array=0-5

# 按区并行求解运行 LP（SLURM array job）——每区一个 task。
# 主进程（协调器）负责 ADMM 协调：广播耦合变量 → 提交 array →
# 聚合结果 → 对偶更新 → 收敛判断。
#
# 用法:
#   SCENARIO="beijing-001" sbatch scripts/sbatch_district.sbatch
#
# 前提：主进程已写共享数据到 data/derived/profiling/{scenario}_district_shared.json
# （config / model_input / capacities / coupling_params 序列化）。
set -euo pipefail
cd /home/ZWZ/ZWZ/CP-202611

SCENARIO="${SCENARIO:-beijing-001}"
SHARED="data/derived/profiling/${SCENARIO}_district_shared.json"

# worktree 裸 venv 无本地包——必须 PYTHONPATH=.（3549/3550 教训）
export PYTHONPATH=.
mkdir -p logs data/derived/profiling

if [[ ! -f "$SHARED" ]]; then
    echo "ERROR: shared data not found: $SHARED" >&2
    echo "Run coordinator first to generate shared data." >&2
    exit 1
fi

# 每区一个 task：SLURM_ARRAY_TASK_ID 即 district 索引
uv run python -m thermanexus.optimization.district solve_single \
    --scenario "$SCENARIO" \
    --district_id "$SLURM_ARRAY_TASK_ID" \
    --shared "$SHARED" \
    --out "data/derived/profiling/${SCENARIO}_district_${SLURM_ARRAY_TASK_ID}.json"
