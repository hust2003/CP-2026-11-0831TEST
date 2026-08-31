#!/bin/bash
#SBATCH --job-name=libr-cop
#SBATCH --output=logs/lithium_bromide_cop_%j.log
#SBATCH --error=logs/lithium_bromide_cop_%j.log
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=02:00:00

# 溴化锂 COP 敏感性（0.1.41）：wuhan-001 投资 LP × {0.7, 1.0, 1.3}。
# 13-zone 投资 LP ~5 min/档（高负载机器）；2h 墙钟余量充足。
set -euo pipefail
cd /home/ZWZ/ZWZ/CP-202611/.claude/worktrees/feat-lithium-bromide

export PYTHONPATH=.
mkdir -p logs
uv run python scripts/lithium_bromide_verify.py
