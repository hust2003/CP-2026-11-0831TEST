"""B1 验收锚：wuhan 48h 闭环复测舒适带命中率（S8 review §4 B1）。

对照基线：S8 review §3——修复前 48/48 步 LP optimal，带 [18,22]°C
命中率 3.4%（多轮 0.8-6.4%）。B1 验收：带内显著提升。
"""

import asyncio
import json

from orchestration.core.planning import run_mpc_closed_loop_pipeline


async def main() -> None:
    res = await run_mpc_closed_loop_pipeline("wuhan-001", n_steps=48, mode="lp")
    band = (18.0, 22.0)
    n_hits = 0
    n_total = 0
    t_min_obs, t_max_obs = 1e9, -1e9
    for ts in res["timesteps"]:
        for z, t in ts["indoor_temp"].items():
            n_total += 1
            t_min_obs = min(t_min_obs, t)
            t_max_obs = max(t_max_obs, t)
            if band[0] <= t <= band[1]:
                n_hits += 1
    # 48/48 步 LP optimal：pipeline 在任一步非 optimal 时抛 RuntimeError（P0-3）
    print(f"n_steps={len(res['timesteps'])} n_zone_hours={n_total}")
    print(f"in_band_ratio: {n_hits}/{n_total} = {n_hits / n_total:.1%}")
    print(f"T_indoor observed range: [{t_min_obs:.2f}, {t_max_obs:.2f}] °C")
    print(f"metrics: {json.dumps(res['metrics'], ensure_ascii=False)}")


if __name__ == "__main__":
    asyncio.run(main())
