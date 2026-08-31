"""方案评价编排测试——virtual-small 真实跑（~2-3min 预算）。

编排层复用 core.planning 流程函数（投资 LP ~30s + 操作 LP ~70s + 财务
分析 1 次投资 LP ~30s）；本测试不做 LP mock——真实跑验证 L1-L6 聚合与
判据契约。K 扫描测试额外一次投资 LP（~30s）。闭环超时/异常分支测试
（_measure_closed_loop）零 LP——monkeypatch pipeline 即返回。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from orchestration.core import planning as planning_module
from orchestration.core.evaluation import _measure_closed_loop, run_evaluation_pipeline
from thermanexus.data.paths import scenario_path

SCENARIO = "virtual-small-001"


def _scenario_available() -> bool:
    return scenario_path(SCENARIO).exists()


@pytest.mark.skipif(not _scenario_available(), reason=f"{SCENARIO} 场景缺失")
def test_evaluation_default_path_l1_l4() -> None:
    """默认路径：投资 LP + 操作 LP → L1-L4 全算；L5/L6 未实测标记。"""
    result = run_evaluation_pipeline(SCENARIO)
    assert result["scenario_id"] == SCENARIO
    assert result["status"] == "ok"
    layers = result["layers"]

    # L1：投资/操作均 optimal；SLP 信号与墙钟时间记录
    l1 = layers["l1_technical"]
    assert l1["investment"]["solver_status"]["value"] == "optimal"
    assert l1["investment"]["solver_status"]["criterion"]["level"] == "pass"
    assert "is_local_optimum" in l1["investment"]
    assert l1["operation"]["solver_status"]["value"] == "optimal"
    assert l1["hardy_cross"]["hardy_cross_posterior"]["criterion"]["level"] == "record"

    # L2：年化总成本为正；全量口径财务
    l2 = layers["l2_economic"]
    assert l2["full_caliber"]["annualized_cost_cny"]["value"] > 0
    assert l2["full_caliber"]["annualized_cost_cny"]["criterion"]["level"] == "pass"
    # virtual-small 无 legacy 基线 → planning 内部解析 None → 全量口径
    inc = l2["incremental_caliber"]
    assert inc["baseline_scenario_id"]["value"] is None
    assert inc["caliber"]["value"] == "full"
    assert inc["note"]["value"] is None

    # L3：全季排放与排放强度已算
    l3 = layers["l3_environmental"]
    assert l3["seasonal_emission_tco2"]["value"] is not None
    assert l3["seasonal_emission_tco2"]["value"] >= 0
    assert l3["marginal_abatement_cost"]["criterion"]["level"] == "record"

    # L4：能流守恒判定 + 输配效率 + 储热 SOC（virtual-small 有 water_tank/pit）
    l4 = layers["l4_engineering"]
    assert l4["energy_conservation"]["criterion"]["level"] in ("pass", "warn")
    assert l4["delivery_efficiency"]["value"] is not None
    assert l4["storage_soc"] != {}  # 有储热 → SOC 判据条目存在
    # virtual-small 一次管网 6 段（spatial.network.pipes）
    assert l4["pipe_diversity"]["n_pipes"]["value"] == 6
    assert l4["pipe_diversity"]["n_distinct_diameters"]["value"] == 2

    # L5/L6：默认关闭 → not_measured 注明
    l5 = layers["l5_dynamic"]
    assert l5["comfort"]["criterion"]["level"] == "record"
    assert "未实测" in l5["comfort"]["criterion"]["reason"]
    l6 = layers["l6_aggregation"]
    assert l6["k_aggregation"]["criterion"]["level"] == "record"

    # 汇总计数
    summary = result["summary"]
    assert summary["pass"] > 0 and summary["record"] > 0
    assert summary["pass"] + summary["warn"] + summary["record"] > 10


@pytest.mark.skipif(not _scenario_available(), reason=f"{SCENARIO} 场景缺失")
def test_evaluation_k_sweep_flag() -> None:
    """L6 K 扫描：K=6 变体 + 基础 K=12 → 参照 = 最大 K。"""
    result = run_evaluation_pipeline(
        SCENARIO, with_k_sweep=True, k_sweep_values=(6,)
    )
    l6 = result["layers"]["l6_aggregation"]
    assert l6["reference_k"]["value"] == 12
    assert "k6" in l6
    assert "k12" in l6
    assert l6["max_abs_error"]["value"] is not None


# ---------------------------------------------------------------------------
# CLI Markdown 渲染（纯函数，零 LP）
# ---------------------------------------------------------------------------


def test_render_markdown_synthetic() -> None:
    """CLI Markdown 渲染：指标表 + 判据标签 + 总览（合成结果 dict）。"""
    from scripts.evaluate_plan import _render_markdown

    result = {
        "scenario_id": "virtual-small-001",
        "status": "ok",
        "generated_at": "2026-08-07T00:00:00+00:00",
        "configuration": {
            "k": 12, "scenario_k": 12,
            "with_closed_loop": False, "closed_loop_n_steps": 168,
            "closed_loop_timeout_s": 900.0, "with_k_sweep": False,
            "k_sweep_values": [3, 6, 9],
        },
        "layers": {
            "l1_technical": {
                "investment": {
                    "solver_status": {
                        "value": "optimal",
                        "criterion": {
                            "level": "pass", "passed": True,
                            "reason": "LP 求解成功（optimal）",
                        },
                    },
                },
            },
            "l2_economic": {
                "full_caliber": {
                    "annualized_cost_cny": {
                        "value": 8.37e8,
                        "criterion": {
                            "level": "pass", "passed": True,
                            "reason": "年化总成本 8.37 亿元",
                        },
                    },
                },
            },
            "l3_environmental": {},
            "l4_engineering": {
                "storage_soc": {
                    "tank": {
                        "z0": {
                            "bottom_fraction": {
                                "value": 0.0,
                                "criterion": {
                                    "level": "pass", "passed": True,
                                    "reason": "触底占比 0.0%",
                                },
                            },
                        },
                    },
                },
            },
            "l5_dynamic": {
                "comfort": {
                    "value": None,
                    "criterion": {
                        "level": "record", "passed": True,
                        "reason": "未实测：闭环默认关闭",
                    },
                },
            },
            "l6_aggregation": {
                "k_aggregation": {
                    "value": None,
                    "criterion": {
                        "level": "record", "passed": True,
                        "reason": "未实测：多 K 扫描默认关闭",
                    },
                },
            },
        },
        "summary": {"pass": 3, "warn": 0, "record": 2},
    }
    md = _render_markdown(result)
    assert "# 方案评价报告 — virtual-small-001" in md
    assert "## L1 技术可行性" in md
    assert "| 3 | 0 | 2 | 5 |" in md
    assert "✅ 达标" in md
    assert "未实测：闭环默认关闭" in md
    assert "| `investment.solver_status` | optimal |" in md
    assert "| `storage_soc.tank.z0.bottom_fraction`" in md


# ---------------------------------------------------------------------------
# L5 闭环超时/异常分支（_measure_closed_loop——monkeypatch pipeline，零 LP）
# ---------------------------------------------------------------------------


def test_measure_closed_loop_timeout_marks_not_measured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """pipeline 抛 TimeoutError → not_measured 注明（超时分支）。"""

    async def _raise_timeout(*args: object, **kwargs: object) -> dict[str, Any]:
        raise TimeoutError("closed loop budget exceeded")

    monkeypatch.setattr(planning_module, "run_mpc_closed_loop_pipeline", _raise_timeout)
    m = _measure_closed_loop("virtual-small-001", n_steps=1, timeout_s=900.0)
    assert m["comfort"]["criterion"]["level"] == "record"
    assert "超时" in m["comfort"]["criterion"]["reason"]


def test_measure_closed_loop_generic_failure_marks_not_measured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """pipeline 抛非超时异常（引擎失败）→ not_measured 注明（不阻断评价）。"""

    async def _raise_runtime(*args: object, **kwargs: object) -> dict[str, Any]:
        raise RuntimeError("simulator engine crashed")

    monkeypatch.setattr(planning_module, "run_mpc_closed_loop_pipeline", _raise_runtime)
    m = _measure_closed_loop("virtual-small-001", n_steps=1, timeout_s=900.0)
    assert m["comfort"]["criterion"]["level"] == "record"
    assert "失败" in m["comfort"]["criterion"]["reason"]
    assert "RuntimeError" in m["comfort"]["criterion"]["reason"]


def test_measure_closed_loop_wait_for_timeout_marks_not_measured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实超时：wait_for 0.01s 预算、pipeline 慢于预算 → not_measured。"""

    async def _slow(*args: object, **kwargs: object) -> dict[str, Any]:
        await asyncio.sleep(60)
        raise AssertionError("unreachable: wait_for 应在预算内取消并抛 TimeoutError")

    monkeypatch.setattr(planning_module, "run_mpc_closed_loop_pipeline", _slow)
    m = _measure_closed_loop("virtual-small-001", n_steps=1, timeout_s=0.01)
    assert m["comfort"]["criterion"]["level"] == "record"
    assert "超时" in m["comfort"]["criterion"]["reason"]
