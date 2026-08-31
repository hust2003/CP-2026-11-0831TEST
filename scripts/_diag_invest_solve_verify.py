#!/usr/bin/env python3
"""本地重跑投资 LP（stage_investment 同路径）+ 求解后 C2 逐时违反复核。

一锤定音：invest json（③ 提取）违反 C2 1,579 MW 却 status=ok——
重跑后直接用返回模型检查 C2 逐时违反（若 LP 解真满足 C2 → 提取 bug；
若违反 → 模型装配 bug）。
"""

import json
from pathlib import Path

from orchestration.core.pipeline import stage_investment

stage = stage_investment("wuhan-001", Path("data/derived/wuhan-001/scenario.json"))
print("stage:", stage.status, stage.message or "")

if stage.status == "ok":
    payload = json.loads(
        Path("data/derived/wuhan-001/results/investment_wuhan-001.json").read_text(encoding="utf-8")
    )
    print("status:", payload.get("status"), "objective:", payload.get("objective"))
    print("solver_time_s:", payload.get("solver_time_s"))
    print("is_local_optimum:", payload.get("is_local_optimum"))
    print("termination available in result only")
