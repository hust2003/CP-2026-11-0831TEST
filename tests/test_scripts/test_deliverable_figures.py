"""S2 出图管线——图函数契约与数据列存在性。

契约测试（不触发绘图）：
- FIGURE_REGISTRY 含 S2 全部 8 幅新图名（main() --only 过滤入口）
- 注册表值均为零参 ``fig_*() -> Path`` 纯函数
- load_operation_result 的数据契约（time 列）；产物未生成时 skip
  （R2/R6 实验未跑，data/derived/xian-54-001/ 尚无 operation_result.json）
"""

from __future__ import annotations

from pathlib import Path

import pytest

import scripts.make_deliverable_figures as mdf
from scripts.make_deliverable_figures import (
    FIGURE_REGISTRY,
    _pareto_mac,
    load_operation_result,
)

_NEW_FIGURES = {
    "fig_cold_snap",
    "fig_typical_days",
    "fig_load_duration",
    "fig_capacity_compare",
    "fig_soc_comfort",
    "fig_sankey",
    "fig_stress_heatmap",
    "fig_pareto_mac",
}


def test_registry_contains_new_figures() -> None:
    """FIGURE_REGISTRY 含 S2 全部 8 幅新图名（--only 过滤入口）。"""
    assert set(FIGURE_REGISTRY) >= _NEW_FIGURES


def test_registry_values_are_zero_arg_fig_functions() -> None:
    """注册表值均为可调用且符合 fig_* 命名（纯函数契约）。"""
    for name, fn in FIGURE_REGISTRY.items():
        assert callable(fn), f"{name} 注册值不可调用"
        assert fn.__name__.startswith("fig_"), f"{name} 非 fig_* 函数"


def test_load_operation_result_columns() -> None:
    """operation 结果 JSON 至少含 time/热源出力列——出图数据契约。

    缺文件（R2/R6 实验产物未生成）时 skip，不阻塞其余契约测试。
    """
    try:
        result = load_operation_result("xian-54-001")
    except FileNotFoundError:
        pytest.skip("xian-54-001 operation_result.json 未生成（R2/R6 实验产物缺失）")
    assert "time" in result
    assert any(k.startswith("supply") for k in result)


def test_flow_total_gwh_scalar_and_dict() -> None:
    """energy_flow 顶层量双形态（标量 / {zone: GWh}）→ 合计 GWh。

    回归：run_r1_end_to_end 生产者把分区明细直接写入 demand_gwh
    （{zone: GWh}），fig_sankey 按契约标量 float() 转换炸 TypeError
    （batch 4 出图作业实测）。
    """
    assert mdf._flow_total_gwh(12.5) == pytest.approx(12.5)
    assert mdf._flow_total_gwh({"0": 1.5, "1": 2.5, "2": 3.0}) == pytest.approx(7.0)
    assert mdf._flow_total_gwh(0.0) == 0.0
    assert mdf._flow_total_gwh(None) == 0.0


def test_fig_cold_snap_empty_soc_skips_axis(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """soc 空数组（无储热场景）不崩——SOC 轴省略，其余子图照画。

    回归：north/smallcity 档 operation_result.json 的 soc=[]（无储热），
    fig_cold_snap 直接 plot 空切片炸 ValueError（shapes (72,) vs (0,)）。
    """
    n = 300
    d = {
        "t_ambient": [0.0] * n,
        "supply_mwh": {"coal_chp": [10.0] * n},
        "time": list(range(n)),
        "soc": [],
        "indoor_temp": {"z1": [20.0] * n},
        "zone_ids": ["z1"],
    }
    monkeypatch.setattr(mdf, "_DEFAULT_OUT", tmp_path)
    monkeypatch.setattr(mdf, "load_operation_result", lambda sid: d)
    out = mdf.fig_cold_snap()
    assert out.name == "fig_cold_snap.png"
    assert out.is_file()


def test_pareto_mac_finite_difference() -> None:
    """MAC = |Δcost / Δemission|（相邻 ε 步中点）。

    回归：分母曾用 ``pts[i][0] - pts[i+1][0]``（升序下恒负 → clamp 成 1e-9），
    MAC 伪值达 1e16 量级；修复后分母为升序正差，wuhan 实测
    650.9/238.0/203.4/141.4 CNY/tCO2 可复现。
    """
    # 构造已知数据：cost 随 emission 上升而上升 → MAC = |20/10| = 2.0
    pts = [(10.0, 100.0), (20.0, 120.0)]
    assert _pareto_mac(pts) == [(15.0, 2.0)]
    # cost 随 emission 上升而下降（wuhan 数据形态）→ 取绝对值后同样为正
    assert _pareto_mac([(10.0, 120.0), (20.0, 100.0)]) == [(15.0, 2.0)]
    # 三点：中点取相邻步中点，Δcost=0 时 MAC=0
    assert _pareto_mac([(0.0, 0.0), (10.0, 50.0), (20.0, 50.0)]) == [
        (5.0, 5.0),
        (15.0, 0.0),
    ]


def test_main_out_dir_copies_not_moves(monkeypatch: pytest.MonkeyPatch,
                                       tmp_path: Path) -> None:
    """--out-dir 用 copy 而非 move：默认目录产物保留（不被删走）。

    回归：main() 曾用 shutil.move 把产物从 docs/deliverables/figures/ 移走，
    自定义 --out-dir 运行时删除已提交的 PNG。
    """
    default_dir = tmp_path / "default"
    out_dir = tmp_path / "out"
    default_dir.mkdir()
    out_dir.mkdir()

    def fake_fig() -> Path:
        p = default_dir / "fig_pareto_mac.png"
        p.write_bytes(b"fake-png")
        return p

    monkeypatch.setattr(mdf, "_DEFAULT_OUT", default_dir)
    monkeypatch.setitem(mdf._ALL_FIGURES, "fig_pareto_mac", fake_fig)
    rc = mdf.main(["--only", "fig_pareto_mac", "--out-dir", str(out_dir)])
    assert rc == 0
    assert (default_dir / "fig_pareto_mac.png").exists()  # 默认目录未被 move 删走
    assert (out_dir / "fig_pareto_mac.png").exists()  # 目标目录得到副本
