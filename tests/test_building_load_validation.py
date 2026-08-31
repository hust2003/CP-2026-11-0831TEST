"""analysis/building_load_validation——qf 静态 vs 物理动态跨源校验（纯函数）。"""

from __future__ import annotations

import numpy as np

from thermanexus.analysis.building_load_validation import (
    compare_type_loads,
    compare_zone_design_vs_demand,
    summarize_city,
)


def test_zone_comparison_known_values():
    design = {"z1": 100.0, "z2": 50.0}
    peak = {"z1": 80.0, "z2": 100.0}
    out = compare_zone_design_vs_demand(design, peak, ["z1", "z2"])
    assert out[0] == {
        "zone_id": "z1",
        "design_heat_load_kW": 100.0,
        "physics_peak_kW": 80.0,
        "ratio_static_over_dynamic": 1.25,
        "deviation_pct": 25.0,
    }
    assert out[1]["ratio_static_over_dynamic"] == 0.5
    assert out[1]["deviation_pct"] == -50.0


def test_zone_comparison_zero_peak_is_nan():
    design = {"z1": 10.0}
    out = compare_zone_design_vs_demand(design, {"z1": 0.0}, ["z1"])
    assert np.isnan(out[0]["ratio_static_over_dynamic"])


def test_city_summary():
    design = {"z1": 100.0, "z2": 50.0}
    peak = {"z1": 80.0, "z2": 100.0}
    zone = compare_zone_design_vs_demand(design, peak, ["z1", "z2"])
    summary = summarize_city(
        zone_comparisons=zone,
        total_design_kW=150.0,
        total_peak_kW=180.0,
        # 150 kW × 1000 / 10⁴ m² = 15.0 W/m²（fixture 自洽口径）
        heated_floor_area_m2=10_000.0,
        zone_consistency_dev_pct={"z1": 0.0, "z2": 0.0},
    )
    assert summary["design_heat_load_kW"] == 150.0
    assert summary["density_W_per_m2"] == 15.0
    # 与 zone 级一致：对比 round(3) 后输出（np.isclose 默认容差收不住 0.833 vs 0.83333…）
    assert summary["ratio_static_over_dynamic"] == round(150.0 / 180.0, 3)
    assert summary["zone_consistency_max_dev_pct"] == 0.0


def test_type_comparison_aggregation_and_interval():
    curves = {
        "residential_heavy": np.full(48, 50.0),
        "residential_light": np.full(48, 30.0),
        "commercial": np.full(48, 20.0),
    }
    area = {"residential": 2000.0, "commercial": 1000.0}
    mapping = {"residential_heavy": "residential", "residential_light": "residential"}
    intervals = {"residential": (30.0, 60.0), "commercial": (50.0, 80.0)}
    out = compare_type_loads(
        area_weighted_qf_W_per_m2={"residential": 40.0, "commercial": 55.0},
        type_curves_kW=curves,
        heated_floor_area_m2=area,
        archetype_to_building_type=mapping,
        interval_W_per_m2=intervals,
    )
    by_type = {t["building_type"]: t for t in out}
    assert by_type["residential"]["physics_peak_qf_W_per_m2"] == 40.0  # (50+30)*1000/2000
    assert by_type["residential"]["peak_hour"] == 0
    # in_interval 判静态加权 qf（对标方法学）：静态 40.0 ∈ [30,60]
    assert by_type["residential"]["in_interval"] is True
    # 20*1000/1000——动态峰值仅输出，不判区间
    assert by_type["commercial"]["physics_peak_qf_W_per_m2"] == 20.0
    # 动态峰值 20.0 远低于区间，但静态 55.0 ∈ [50,80] → True（判静态）
    assert by_type["commercial"]["in_interval"] is True  # 静态 55.0 ∈ [50,80]


def test_render_markdown_golden():
    """render_markdown 对最小合法 report dict 无 KeyError，输出含表头与数据行。"""
    from thermanexus.analysis.building_load_validation import render_markdown

    report = {
        "city": "test",
        "generated_at": "2026-08-11 00:00:00",
        "zone_comparison": [
            {
                "zone_id": "0", "design_heat_load_kW": 100.0, "physics_peak_kW": 80.0,
                "ratio_static_over_dynamic": 1.25, "deviation_pct": 25.0,
            }
        ],
        "type_comparison": [
            {
                "building_type": "residential",
                "area_weighted_qf_W_per_m2": 40.0,
                "physics_peak_qf_W_per_m2": 35.0,
                "peak_hour": 8,
                "type_interval_W_per_m2": [30.0, 64.0],
                "in_interval": True,
            }
        ],
        "city_summary": {
            "design_heat_load_kW": 100.0, "physics_peak_kW": 80.0,
            "density_W_per_m2": 43.4, "ratio_static_over_dynamic": 1.25,
            "zone_consistency_max_dev_pct": 0.0, "n_zones": 1,
        },
        "caveats": ["注记一"],
    }
    md = render_markdown(report)
    assert "| zone | 设计负荷 kW |" in md
    assert "| 0 | 100.0 | 80.0 | 1.25 | 25.0 |" in md
    assert "| 类型 | 静态加权 qf" in md
    assert "静态落区间" in md
    assert "zone 自洽最大偏差 %" in md
    assert "| 30.0–64.0 | True |" in md
    assert "- 注记一" in md
    # 缺省字段防御
    md2 = render_markdown({"city": "x", "zone_comparison": [], "type_comparison": [],
                           "city_summary": {"n_zones": 0, "density_W_per_m2": float("nan"),
                                            "ratio_static_over_dynamic": None}})
    assert "nan" in md2 or "None" in md2  # 不抛 KeyError 即可


def test_type_comparison_defensive_branches():
    from thermanexus.analysis.building_load_validation import compare_type_loads

    out = compare_type_loads(
        area_weighted_qf_W_per_m2={},
        type_curves_kW={"residential_heavy": np.zeros(24)},
        heated_floor_area_m2={},  # area 缺失 → peak_qf NaN、in_interval None
        archetype_to_building_type={},  # 无映射 → 原键保留
        interval_W_per_m2={},  # 区间缺失 → in_interval None
    )
    assert out[0]["building_type"] == "residential_heavy"
    assert np.isnan(out[0]["physics_peak_qf_W_per_m2"])
    assert out[0]["in_interval"] is None


def test_summarize_city_empty_dev_dict():
    from thermanexus.analysis.building_load_validation import summarize_city

    s = summarize_city([], total_design_kW=0.0, total_peak_kW=0.0,
                       heated_floor_area_m2=0.0, zone_consistency_dev_pct={})
    assert s["zone_consistency_max_dev_pct"] == 0.0
    assert s["n_zones"] == 0
    assert np.isnan(s["density_W_per_m2"])
    assert s["ratio_static_over_dynamic"] is None
