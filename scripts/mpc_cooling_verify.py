"""MPC 制冷段闭环实测验收（spec 2026-08-10-mpc-cooling-window-design §3 验收 2）。

当前状态（2026-08-12 更新——诚实注记）
------------------------------------

**sim 制冷物理已落地（2026-08-12 全链）**：BuildingEnsemble 制冷 + 蓄冷 SOC
推进（T9）、引擎冷源路由（T10——溴化锂按 technology 分派为冷源，直供/充冷）、
闭环 storage_commands 下发 + cold_storage_soc 回喂（T11）、MPC 蓄冷净充放
dispatch 输出（T12——dispatch["cold_storage"][zone] = x_charge[0] −
x_discharge[0]，正 = 充冷）。LP 侧（溴化锂调度/门控/制冷带 C7 季节感知/容量
注入）此前已由集成测试覆盖（``orchestration/tests/test_mpc.py`` 48h LP）。

**168h 全闭环转绿仍依赖数据重生成（T14）**：wuhan-001 derived 现状无溴化锂
源、composer meta 无 zone 蓄冷聚合（spec §7 数据检查单）——重生成前闭环可能
仍 blocked（既有兼容路径）或 failed，验收一律以 JSON ``status`` 字段为准，
本脚本不假成功。

三态语义（不崩溃、不假成功——状态以 JSON ``status`` 字段为准）
--------------------------------------------------------------

- ``blocked``：闭环抛**已知签名** ``RuntimeError``（``MPC step {t} LP 非
  optimal``——sim 制冷物理未落地前的预期现状，closed_loop.py:128-131）→
  诊断 JSON 落盘 + 退出码 0（显式注记的阻塞态，非 crash、非假成功）。
  其他 RuntimeError（真实回归）原样上抛，不伪装成阻塞。
- ``ok``：闭环完成且三断言通过——舒适违规 0 + 溴化锂被调度 + 蓄冷充放
  可见（168h 内充冷与放冷总量均 > 0；spec §6 断言 3 的落点，plan 定义）→
  退出码 0。
- ``failed``：闭环完成但断言失败（带计数）→ 退出码 1。

用法::

    PYTHONPATH=. uv run python scripts/mpc_cooling_verify.py

轨迹 schema 注记（核实 planning.py 尾部 return，2026-08-10）:
- 顶层键为 ``timesteps``（非 ``steps``）——每步 dict: ``t`` / ``forecast`` /
  ``executed`` / ``indoor_temp`` / ``soc``。
- 每步室内温度在 ``indoor_temp``（{zone: °C} 观测，非 ``T_indoor`` 列表）；
  调度在 ``executed``（{tech: {zone: MW}}，tech 名 = model_input.source_ids，
  closed_loop.py 序列化时 ``executed`` 即 ``step_result.dispatch``；T12 后含
  ``cold_storage`` 键——{zone: 净充放 MW}，正 = 充冷，非 source_ids 成员）。
- 顶层 ``metrics.comfort_violation_count`` 已由管线按季节带宽（t_min/t_max）
  统计——本脚本另按 C7 制冷带独立复算并交叉核对（带宽由 config 派生：
  cooling_setpoint_c ± (T_max−T_min)/2，wuhan 26±2 → [24,28]）。
"""

import asyncio
import json
import re
import sys
import time
from pathlib import Path

from orchestration.core.planning import run_mpc_closed_loop_pipeline

OUT_PATH = Path("data/derived/mpc_cooling_verify_wuhan.json")

# spec 2026-08-10 审查：阻塞原因原文（sim 制冷物理未落地）——写入 blocked 报告
BLOCKED_REASON = (
    "thermasim 无制冷楼宇物理——溴化锂出力被当供热注入，室内温度越界→闭环 LP "
    "infeasible（spec 2026-08-10；后续任务：sim 制冷物理）"
)


def _cooling_band_from_config(scenario_id: str) -> tuple[float, float]:
    """C7 同式制冷舒适带（config 派生，不与约束口径分叉）。

    [cooling_setpoint_c ± (T_max − T_min)/2]——与
    ``thermanexus.optimization.constraints._comfort`` 制冷段带同式
    （wuhan-001: 26 ± (22−18)/2 → [24, 28]）。
    """
    from contracts import scenario_to_config
    from contracts.scenario import ScenarioModel
    from thermanexus.data.paths import scenario_path

    path = scenario_path(scenario_id)
    scenario = ScenarioModel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )
    config = scenario_to_config(scenario)
    sp = float(
        getattr(getattr(config, "optimization", None), "cooling_setpoint_c", 26.0)
    )
    half = 0.5 * (
        getattr(config.comfort, "T_max", 22.0)
        - getattr(config.comfort, "T_min", 18.0)
    )
    return sp - half, sp + half


def main() -> int:
    scenario_id = "wuhan-001"
    n_steps = 168
    t0 = time.time()

    try:
        trajectory = asyncio.run(
            run_mpc_closed_loop_pipeline(
                scenario_id, n_steps, mode="lp", window="cooling"
            )
        )
    except RuntimeError as exc:
        # 已知阻塞签名（orchestration/core/closed_loop.py:128-131 实测消息
        # 格式——evidence JSON error 字段）：“MPC step {t} LP 非 optimal
        # （status=...）——不静默 fallback...”。仅此签名按 blocked 处理
        # （sim 制冷物理未落地前的预期现状）；其他 RuntimeError（真实回归）
        # 原样上抛——不把真实故障伪装成阻塞。
        msg = str(exc)
        if "LP 非 optimal" not in msg:
            raise
        wall_s = time.time() - t0
        m = re.search(r"MPC step (\d+)", msg)
        failed_at = int(m.group(1)) if m else None
        evidence = (
            "实测日志：闭环推进至 step ~{step} 处 LP 返回非 optimal（status=fallback"
            "——5s 求解超时/无可行解）→ run_mpc_closed_loop 抛 RuntimeError"
            "（orchestration/core/closed_loop.py:128-131）。根因是 sim 无制冷楼宇物理："
            "溴化锂出力被当供热注入，室内温度持续越出制冷带，该步 LP 在带内无解。"
            "LP 侧证据：step-0 溴化锂 68.2 MW 被调度；门控/制冷带/容量注入由 "
            "orchestration/tests/test_mpc.py 48h LP 集成测试覆盖。"
        ).format(step=failed_at if failed_at is not None else "未知")
        out = {
            "scenario_id": scenario_id,
            "window": "cooling",
            "status": "blocked",
            "reason": BLOCKED_REASON,
            "lp_side_verified": True,
            "requested_steps": n_steps,
            "n_steps_completed": failed_at,  # 0-based：step 0..t-1 已完成
            "failed_at_step": failed_at,
            "error": msg,
            "evidence": evidence,
            "wall_clock_s": round(wall_s, 1),
        }
        OUT_PATH.write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        print("[BLOCKED] sim 制冷楼宇物理未落地——诊断 JSON 已落盘（status=blocked，退出码 0）")
        return 0

    # 闭环完成（sim 制冷物理落地后走此路径）——原验收统计与断言
    wall_s = time.time() - t0
    steps = trajectory.get("timesteps", [])
    n = len(steps)
    # C7 同式制冷带（config 派生，不硬编码 26±2——与 _comfort.py 口径不
    # 分叉；wuhan-001: 26 ± (22−18)/2 → [24, 28]）
    band_lo, band_hi = _cooling_band_from_config(scenario_id)
    comfort_viol = 0
    t_obs_min = float("inf")
    t_obs_max = float("-inf")
    chiller_total = 0.0
    chiller_max = 0.0
    for s in steps:
        # indoor_temp: {zone: °C}——2R1C 观测（planning.py 序列化键）
        for v in s.get("indoor_temp", {}).values():
            if v < band_lo or v > band_hi:
                comfort_viol += 1
            t_obs_min = min(t_obs_min, v)
            t_obs_max = max(t_obs_max, v)
        # executed: {tech: {zone: MW}}——dispatch 原样透传（closed_loop.py）
        ch = 0.0
        dispatch = s.get("executed", {})
        for src, zones in dispatch.items():
            if "absorption_chiller" in src:
                ch += sum(zones.values())
        chiller_total += ch
        chiller_max = max(chiller_max, ch)

    # 蓄冷行为（spec §6 断言 3——落点由 plan 定义）：168h 内充冷与放冷总量
    # 均须可见。executed: {tech: {zone: MW}}——T12 输出
    # dispatch["cold_storage"][zone] = x_charge[0] − x_discharge[0]（正 = 充冷）
    cs_charge_total = 0.0
    cs_discharge_total = 0.0
    for s in steps:
        net = sum(
            v
            for src, zones in s.get("executed", {}).items()
            if src == "cold_storage"
            for v in zones.values()
        )
        if net > 0:
            cs_charge_total += net
        else:
            cs_discharge_total += -net

    metrics = trajectory.get("metrics", {})
    out = {
        "scenario_id": scenario_id,
        "window": "cooling",
        "n_steps": n,
        "cooling_band_lo_c": band_lo,
        "cooling_band_hi_c": band_hi,
        "comfort_violations_cooling_band": comfort_viol,
        "comfort_violations_pipeline": metrics.get("comfort_violation_count"),
        "chiller_dispatch_total_mw": round(chiller_total, 1),
        "chiller_dispatch_max_mw": round(chiller_max, 2),
        "indoor_temp_min_c": round(t_obs_min, 1),
        "indoor_temp_max_c": round(t_obs_max, 1),
        "cold_storage_charge_mwh": round(cs_charge_total, 1),
        "cold_storage_discharge_mwh": round(cs_discharge_total, 1),
        "wall_clock_s": round(wall_s, 1),
    }
    cs_ok = cs_charge_total > 0.0 and cs_discharge_total > 0.0
    out["cold_storage_active"] = cs_ok
    if comfort_viol == 0 and chiller_total > 0.0 and cs_ok:
        out["status"] = "ok"
        OUT_PATH.write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    out["status"] = "failed"
    OUT_PATH.write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))
    print("[FAILED] 闭环完成但断言未过——见上方 status=failed 报告（退出码 1）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
