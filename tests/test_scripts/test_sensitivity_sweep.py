"""C6 敏感性 sweep——扰动定义与 Tornado 数据。

单变量扰动（互不叠加）：煤价/气价 ±30%、碳价 0-500、需求 ±10%/±20%、
折现率 3-10%。Tornado 行 = 每参数相对基线 LCOH 的最大偏差 %，按影响
降序（影响大者排前）。
"""

from __future__ import annotations

import json

import pytest

from orchestration.experiments.sensitivity_sweep import (
    _apply_perturbation,
    flattened_points,
    output_notes,
    perturbation_grid,
    tornado_rows,
)


def test_perturbation_grid_known_params() -> None:
    """5 参数齐备；碳价档位含 0 与 500（plan 锚点）。"""
    grid = perturbation_grid()
    assert set(grid) >= {
        "coal_price",
        "gas_price",
        "carbon_price",
        "demand",
        "discount_rate",
    }
    # 碳价列表含 0 与 500
    assert 0 in grid["carbon_price"] and 500 in grid["carbon_price"]


def test_tornado_rows_sorted_by_impact() -> None:
    """影响 = 相对基线的最大偏差 %（±10 → 4%），按影响降序（plan 锚点）。

    low_value/high_value = low/high LCOH 处对应的扰动值（审查反馈配对）。
    """
    base = {"lcoh": 250.0}
    results = {
        "coal_price": [240.0, 260.0],   # 影响 ±10 → 4%
        "gas_price": [245.0, 255.0],    # 影响 ±5 → 2%
    }
    grid = {
        "coal_price": [0.7, 1.3],
        "gas_price": [0.7, 1.3],
    }
    rows = tornado_rows(base_lcoh=base["lcoh"], results=results, grid=grid)
    assert rows[0]["param"] == "coal_price"  # 影响最大者排第一
    assert rows[0]["impact"] == pytest.approx(10.0 / 250.0 * 100.0)
    assert rows[0]["low"] == 240.0 and rows[0]["low_value"] == 0.7
    assert rows[0]["high"] == 260.0 and rows[0]["high_value"] == 1.3
    assert rows[1]["param"] == "gas_price"
    assert rows[1]["impact"] == pytest.approx(5.0 / 250.0 * 100.0)


def test_tornado_rows_skips_none_points() -> None:
    """求解失败点（None）不参与 min/max/偏差——行仍可用。"""
    rows = tornado_rows(
        base_lcoh=250.0,
        results={"coal_price": [240.0, None, 260.0]},
        grid={"coal_price": [0.7, 1.0, 1.3]},
    )
    assert len(rows) == 1
    assert rows[0]["low"] == 240.0
    assert rows[0]["high"] == 260.0
    assert rows[0]["impact"] == pytest.approx(10.0 / 250.0 * 100.0)
    # 配对按索引对齐：low@240.0 ← 档位 0.7，high@260.0 ← 档位 1.3（1.0 为基线档）
    assert rows[0]["low_value"] == 0.7
    assert rows[0]["high_value"] == 1.3


def test_tornado_rows_grid_mismatch_raises() -> None:
    """网格档位数与 results 长度不一致时报错（low/high_value 配对前提）。"""
    with pytest.raises(ValueError, match="align 1:1"):
        tornado_rows(
            base_lcoh=250.0,
            results={"coal_price": [240.0, 260.0]},
            grid={"coal_price": [0.7, 1.0, 1.3]},
        )


def test_output_notes_physics_annotations() -> None:
    """notes 字段含需求低敏感性物理说明 + 碳价最敏感预期确认（审查反馈）。"""
    notes = output_notes()
    assert len(notes) >= 2
    joined = "\n".join(notes)
    # 需求 0.47% 机理：LCOH 分母/可变 OPEX 随需求等比放大，仅固定成本打破比例性
    assert "需求" in joined and "0.47%" in joined
    assert "年供热量" in joined and "可变 OPEX" in joined
    # 碳价最敏感（20.10%）预期确认
    assert "碳价" in joined and "20.10%" in joined


def test_flattened_points_order_and_count() -> None:
    """展平网格 20 点，顺序 = 键序 × 档位序（SLURM 数组索引 1-20 映射）。"""
    points = flattened_points(perturbation_grid())
    assert len(points) == 20
    assert points[0] == ("coal_price", 0.7)
    assert points[2] == ("coal_price", 1.3)
    assert points[3] == ("gas_price", 0.7)
    assert points[-1] == ("discount_rate", 0.10)


def test_apply_perturbation_field_paths() -> None:
    """5 参数在场景 JSON 的实际字段路径（2026-08-13 virtual-medium-001 实测）。"""
    base = {
        "economic": {
            "discount_rate": 0.05,
            "fuel_prices": {
                "coal_CNY_per_MWh": 120.0,
                "natural_gas_CNY_per_MWh": 300.0,
            },
            "carbon_price_CNY_per_tCO2": 80.0,
        },
        "spatial": {
            "zones": [
                {
                    "building_archetypes": [
                        {
                            "type": "residential_light",
                            "count": 10,
                            "total_floor_area_m2": 1000.0,
                        },
                    ],
                },
            ],
        },
    }
    # 煤/气价：倍数扰动 economic.fuel_prices.*
    assert _apply_perturbation(base, "coal_price", 1.3)["economic"][
        "fuel_prices"
    ]["coal_CNY_per_MWh"] == pytest.approx(156.0)
    assert _apply_perturbation(base, "gas_price", 0.7)["economic"][
        "fuel_prices"
    ]["natural_gas_CNY_per_MWh"] == pytest.approx(210.0)
    # 碳价/折现率：绝对值覆盖 economic.*
    assert _apply_perturbation(base, "carbon_price", 500.0)["economic"][
        "carbon_price_CNY_per_tCO2"
    ] == 500.0
    assert _apply_perturbation(base, "discount_rate", 0.10)["economic"][
        "discount_rate"
    ] == 0.10
    # 需求：楼面面积整体缩放（demand 对面积严格线性）
    d = _apply_perturbation(base, "demand", 1.2)
    assert d["spatial"]["zones"][0]["building_archetypes"][0][
        "total_floor_area_m2"
    ] == pytest.approx(1200.0)
    # 深拷贝：原 dict 不被修改
    assert base["economic"]["fuel_prices"]["coal_CNY_per_MWh"] == 120.0
    assert base["spatial"]["zones"][0]["building_archetypes"][0][
        "total_floor_area_m2"
    ] == 1000.0


def test_apply_perturbation_unknown_param_raises() -> None:
    """未知参数名报 ValueError（不静默 no-op）。"""
    from orchestration.experiments.sensitivity_sweep import _apply_perturbation

    with pytest.raises(ValueError, match="unknown perturbation param"):
        _apply_perturbation({"economic": {}}, "electricity_price", 1.2)


def _point_record(
    index: int, param: str, value: float, lcoh: float | None,
    error: str | None = None,
) -> dict[str, object]:
    """构造单点输出文件记录（schema 同 _run_single_point 落盘格式）。"""
    return {
        "scenario": "x_test",
        "point_index": index,
        "param": param,
        "value": value,
        "base_lcoh": lcoh if index == 0 else None,
        "lcoh": lcoh,
        "error": error,
        "notes": [],
    }


def test_merge_points_assembles_final_json(tmp_path, monkeypatch) -> None:
    """单点文件汇总 → 完整 Tornado JSON（schema 同全量模式，含 notes）。"""
    import orchestration.experiments.sensitivity_sweep as ss

    monkeypatch.setattr(ss, "_DERIVED", tmp_path)
    grid = {"coal_price": [0.7, 1.3]}
    ss._point_path("x_test", 0).write_text(
        json.dumps(_point_record(0, "base", 1.0, 250.0)), encoding="utf-8"
    )
    ss._point_path("x_test", 1).write_text(
        json.dumps(_point_record(1, "coal_price", 0.7, 240.0)), encoding="utf-8"
    )
    ss._point_path("x_test", 2).write_text(
        json.dumps(_point_record(2, "coal_price", 1.3, 260.0)), encoding="utf-8"
    )

    assert ss._merge_points("x_test", grid) == 0
    merged = json.loads(
        (tmp_path / "sensitivity_tornado_x_test.json").read_text(encoding="utf-8")
    )
    assert merged["base_lcoh"] == 250.0
    assert merged["results"] == {"coal_price": [240.0, 260.0]}
    assert merged["notes"] == ss.output_notes()
    row = merged["rows"][0]
    assert row["low"] == 240.0 and row["low_value"] == 0.7
    assert row["high"] == 260.0 and row["high_value"] == 1.3
    assert row["impact"] == pytest.approx(10.0 / 250.0 * 100.0)


def test_merge_points_missing_file_counts_as_failure(tmp_path, monkeypatch) -> None:
    """缺失的单点文件按求解失败处理（results None + errors 记录），其余照常。"""
    import orchestration.experiments.sensitivity_sweep as ss

    monkeypatch.setattr(ss, "_DERIVED", tmp_path)
    grid = {"coal_price": [0.7, 1.3]}
    ss._point_path("x_test", 0).write_text(
        json.dumps(_point_record(0, "base", 1.0, 250.0)), encoding="utf-8"
    )
    ss._point_path("x_test", 2).write_text(
        json.dumps(_point_record(2, "coal_price", 1.3, 260.0)), encoding="utf-8"
    )

    assert ss._merge_points("x_test", grid) == 0
    merged = json.loads(
        (tmp_path / "sensitivity_tornado_x_test.json").read_text(encoding="utf-8")
    )
    assert merged["results"] == {"coal_price": [None, 260.0]}
    assert "coal_price=0.7" in merged["errors"]
    # 单点失败不拖垮整行——high 侧仍参与偏差
    assert merged["rows"][0]["impact"] == pytest.approx(10.0 / 250.0 * 100.0)


def test_merge_points_missing_baseline_returns_1(tmp_path, monkeypatch) -> None:
    """基线文件缺失时汇总失败（rc=1），不产出残缺 Tornado。"""
    import orchestration.experiments.sensitivity_sweep as ss

    monkeypatch.setattr(ss, "_DERIVED", tmp_path)
    assert ss._merge_points("x_test", {"coal_price": [0.7, 1.3]}) == 1
    assert not (tmp_path / "sensitivity_tornado_x_test.json").exists()
