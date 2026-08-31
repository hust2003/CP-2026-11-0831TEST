"""C5 MPC 模式对比——指标计算。"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest

from orchestration.experiments.mpc_mode_compare import (
    _PROJECT_ROOT,
    _build_parser,
    _count_violations,
    _dispatch_cost_cny,
    _is_grid_electric,
    _json_safe,
    _marginal_cost_routing,
    _nn_models_available,
    cost_diff_pct,
    summarize_modes,
    write_summary,
)


def test_cost_diff_pct() -> None:
    assert cost_diff_pct(cost_nn=102.0, cost_lp=100.0) == pytest.approx(2.0)
    assert cost_diff_pct(cost_nn=100.0, cost_lp=100.0) == 0.0


def test_cost_diff_pct_zero_lp_baseline() -> None:
    """LP 成本退化（全免费源出力）时分母保护：同为 0 → 0.0，NN 非 0 → inf。"""
    assert cost_diff_pct(cost_nn=0.0, cost_lp=0.0) == 0.0
    assert cost_diff_pct(cost_nn=5.0, cost_lp=0.0) == float("inf")


def test_summarize_modes_schema() -> None:
    lp = {"mode": "lp", "step_ms": [500.0], "cost_total": 100.0, "violations": 0}
    nn = {"mode": "nn", "step_ms": [12.0], "cost_total": 102.0, "violations": 0}
    s = summarize_modes(lp=lp, nn=nn)
    assert set(s) == {"lp", "nn"}
    assert s["nn"]["speedup_x"] == pytest.approx(41.67, abs=0.01)
    assert s["nn"]["cost_diff_pct"] == pytest.approx(2.0)


def test_count_violations_band() -> None:
    """室温越界计数：[18,22]°C 带外 zone-hour 数（b1 同口径）。"""
    steps = [
        {"indoor_temp": {"z1": 20.0, "z2": 17.5, "z3": 22.5}},
        {"indoor_temp": {"z1": 18.0, "z2": 22.0}},
    ]
    assert _count_violations(steps) == 2


def test_dispatch_cost_sum_of_marginal_times_mw() -> None:
    """成本 = Σ_t Σ_src 边际成本 × 该时该源全 zone 出力（MW→MWh/h）。"""
    steps = [
        {"executed": {"coal_chp": {"z1": 2.0}, "solar_thermal": {"z1": 5.0}}},
        {"executed": {"coal_chp": {"z1": 1.0}}},
    ]
    mc = {"coal_chp": 100.0, "solar_thermal": 0.0}
    assert _dispatch_cost_cny(steps, mc) == pytest.approx(300.0)


def test_is_grid_electric_single_source_of_truth() -> None:
    """六模式清单单点引用：脚本不得再复制 _base_model 的判定（漂移归零）。"""
    from thermanexus.optimization._base_model import (
        _is_grid_electric as base_is_grid_electric,
    )

    assert _is_grid_electric is base_is_grid_electric


def _base_model_routing_reference(cfg, source_ids: list[str]) -> dict[str, float]:
    """逐字镜像 _base_model.py:501-528 的 fuel_cost/efficiency 初始化循环。

    脚本侧 fuel_defaults 三键 / 0.85 缺省 / 目录价优先逻辑的任何漂移都会
    在此等价性冒烟中暴露（_is_grid_electric 本身已单点引用，无需镜像）。
    """
    fuel_defaults = {
        "coal_chp": cfg.economic.fuel_prices.coal_CNY_per_MWh,
        "gas_boiler": cfg.economic.fuel_prices.natural_gas_CNY_per_MWh,
        "biomass_boiler": cfg.economic.fuel_prices.biomass_CNY_per_MWh,
    }
    elec_price = cfg.economic.electricity_price_CNY_per_MWh
    te = cfg.techno_economic
    out: dict[str, float] = {}
    for i in source_ids:
        fuel = fuel_defaults.get(i, elec_price if _is_grid_electric(i) else 0.0)
        eff = 0.85
        if te is not None:
            sp = te.source_params.get(i)
            if sp is not None:
                eff = sp.efficiency if sp.efficiency else 0.85
        out[i] = fuel / eff
    return out


def test_marginal_routing_matches_base_model_formula() -> None:
    """fuel_defaults/eff 路由与 _base_model 构造等价（冒烟，覆盖全分支）。"""
    fp = SimpleNamespace(
        coal_CNY_per_MWh=350.0,
        natural_gas_CNY_per_MWh=420.0,
        biomass_CNY_per_MWh=280.0,
    )
    te = SimpleNamespace(
        source_params={
            "coal_chp": SimpleNamespace(efficiency=0.88),
            "ashp": SimpleNamespace(efficiency=3.2),
            "solar_thermal": SimpleNamespace(efficiency=0.9),
        }
    )
    config = SimpleNamespace(
        economic=SimpleNamespace(
            fuel_prices=fp, electricity_price_CNY_per_MWh=650.0
        ),
        techno_economic=te,
    )
    source_ids = [
        "coal_chp",  # fuel_defaults 键 + 目录效率
        "gas_boiler",  # fuel_defaults 键 + 0.85 缺省
        "biomass_boiler",
        "ashp",  # 电网电（电价） + 目录效率（COP）
        "eboiler",  # 电网电 + 0.85 缺省
        "solar_thermal",  # 免费源
        "geothermal",  # 非清单源 → 免费
    ]
    assert _marginal_cost_routing(config, source_ids) == pytest.approx(
        _base_model_routing_reference(config, source_ids)
    )
    # techno_economic=None → 效率整体回退 0.85（与 _base_model 一致）
    config_no_te = SimpleNamespace(economic=config.economic, techno_economic=None)
    assert _marginal_cost_routing(config_no_te, ["gas_boiler", "ashp"]) == (
        pytest.approx({"gas_boiler": 420.0 / 0.85, "ashp": 650.0 / 0.85})
    )


def test_nn_models_available_missing_returns_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """模型目录无文件 → False（存在性预检，不触发 ORT 探测）。"""
    monkeypatch.setenv("THERMANEXUS_MODEL_DIR", str(tmp_path))
    assert _nn_models_available() is False


def test_json_safe_inf_to_null() -> None:
    """inf 必须落盘 null——裸 Infinity 非严格 JSON，TS 消费者会炸。

    内存口径不变（summarize_modes 仍返回 inf——报告打印依赖），仅序列化
    层净化；Python json.loads 兼容（None）；报告口径 null=无真实加速。
    """
    s = summarize_modes(
        lp={"mode": "lp", "step_ms": [500.0], "cost_total": 0.0, "violations": 0},
        nn={"mode": "nn", "step_ms": [0.0], "cost_total": 5.0, "violations": 0},
    )
    assert s["nn"]["speedup_x"] == float("inf")
    assert s["nn"]["cost_diff_pct"] == float("inf")
    text = json.dumps(_json_safe(s), ensure_ascii=False)
    assert "Infinity" not in text
    loaded = json.loads(text)
    assert loaded["nn"]["speedup_x"] is None
    assert loaded["nn"]["cost_diff_pct"] is None


def test_write_summary_writes_to_out_path(tmp_path) -> None:
    """write_summary 落盘指定 --out 路径（默认路径不受影响，父目录自建）。"""
    s = summarize_modes(
        lp={"mode": "lp", "step_ms": [500.0], "cost_total": 100.0, "violations": 0},
        nn={"mode": "nn", "step_ms": [12.0], "cost_total": 102.0, "violations": 0},
    )
    out = tmp_path / "sub" / "mpc_compare_test.json"
    write_summary(s, out)
    assert out.is_file()
    loaded = json.loads(out.read_text(encoding="utf-8"))
    assert loaded["nn"]["speedup_x"] == pytest.approx(41.67, abs=0.01)
    assert loaded["nn"]["cost_diff_pct"] == pytest.approx(2.0)


def test_out_default_unchanged_and_overridable() -> None:
    """--out 默认保持 legacy 路径（兼容既有落盘契约），显式传参覆盖。"""
    p = _build_parser()
    assert p.parse_args([]).out == (
        _PROJECT_ROOT / "data" / "derived" / "mpc_compare.json"
    )
    assert str(p.parse_args(["--out", "data/derived/mpc_compare_x.json"]).out) == (
        "data/derived/mpc_compare_x.json"
    )


def test_nn_models_available_corrupt_onnx_returns_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path, caplog
) -> None:
    """文件存在但损坏（InferenceSession 失败）→ False + logger.warning 说明。"""
    pytest.importorskip("onnxruntime")
    (tmp_path / "load_forecast.onnx").write_bytes(b"not a real onnx")
    (tmp_path / "mpc_policy.onnx").write_bytes(b"not a real onnx")
    monkeypatch.setenv("THERMANEXUS_MODEL_DIR", str(tmp_path))
    with caplog.at_level(logging.WARNING, logger="orchestration.experiments.mpc_mode_compare"):
        assert _nn_models_available() is False
    assert any("预检加载失败" in r.message for r in caplog.records)
