"""P1-4 exergy_compare——exergy 记账与 C14 开关模型变体纯函数测试。"""
from __future__ import annotations

import pytest

from orchestration.experiments.exergy_compare import (
    _aux_op_names,
    build_mechanism_note,
    c6_forced_high_grade_share,
    cascade_filtered_names,
    exergy_accounting,
    grade_matching_metrics,
    same_solution_summary,
)


def _tiny_inputs() -> dict:
    """2 源 × 2 时步手工场景：coal（高品位 90°C）5MW、hp（低温 55°C）5MW，
    死态 0°C 恒定。卡诺因子：coal 1-273/363=0.2479，hp 1-273/328=0.1677。"""
    return {
        "supply_by_source": {
            "coal_chp": [5.0, 5.0],
            "air_source_hp": [5.0, 5.0],
        },
        "source_t_max": {"coal_chp": 90.0, "air_source_hp": 55.0},
        "demand_high": [4.0, 4.0],
        "demand_low": [6.0, 6.0],
        "t_ambient": [0.0, 0.0],
    }


def test_exergy_accounting_hand_computed() -> None:
    """手工核对：输入 = Σ 源出力 × 卡诺因子；输出 = 需求品位 × 卡诺因子。"""
    out = exergy_accounting(**_tiny_inputs())
    # 输入：coal 10 MWh × 0.2479 + hp 10 × 0.1677
    assert out["exergy_input_total_mwh"] == 10.0 * (1 - 273.15 / 363.15) + 10.0 * (
        1 - 273.15 / 328.15
    )
    # 输出：高温 8 MWh × (1−273.15/363.15) + 低温 12 MWh × (1−273.15/333.15)
    high_out = 8.0 * (1 - 273.15 / 363.15)
    low_out = 12.0 * (1 - 273.15 / 333.15)
    assert out["exergy_output_high_mwh"] == high_out
    assert out["exergy_output_low_mwh"] == low_out
    assert out["exergy_output_total_mwh"] == high_out + low_out
    assert out["eta_ex"] == (high_out + low_out) / out["exergy_input_total_mwh"]
    # 高品位占比（能量口径，非 exergy）：coal 10 / 总量 20 = 0.5
    assert out["high_grade_share"] == 0.5


def test_exergy_accounting_by_grade_high_low() -> None:
    """分品位效率：high 品位输入只计高品位源（coal），medium 恒 0。"""
    out = exergy_accounting(**_tiny_inputs())
    assert out["by_grade"]["high"] == (
        out["exergy_output_high_mwh"]
        / (10.0 * (1 - 273.15 / 363.15))
    )
    assert out["by_grade"]["medium"] == 0.0
    assert 0.0 <= out["by_grade"]["low"] <= 1.0


def test_cascade_filtered_names_toggles() -> None:
    """C14 开关：cascade_filtered_names 过滤 'cascade'（开=原样，关=剔除）。

    约束列表为模块常量（_registry.py），C14 门控在 ModelInput 注入
    （管线恒注入 demand 分级）——开关只能在约束列表达成，纯列表过滤。
    """
    from thermanexus.optimization.constraints import (
        INVESTMENT_CONSTRAINTS,
        OPERATION_CONSTRAINTS,
    )

    assert "cascade" in INVESTMENT_CONSTRAINTS
    assert "cascade" in OPERATION_CONSTRAINTS
    off_inv = cascade_filtered_names(INVESTMENT_CONSTRAINTS, with_cascade=False)
    assert "cascade" not in off_inv
    assert len(off_inv) == len(INVESTMENT_CONSTRAINTS) - 1
    assert cascade_filtered_names(INVESTMENT_CONSTRAINTS, with_cascade=True) == list(
        INVESTMENT_CONSTRAINTS
    )
    off_op = cascade_filtered_names(OPERATION_CONSTRAINTS, with_cascade=False)
    assert "cascade" not in off_op
    assert len(off_op) == len(OPERATION_CONSTRAINTS) - 1


def _side_record(
    exergy: dict, supply: dict, cost: float, status: str = "optimal",
) -> dict:
    """``_run_operation_side`` 侧记录形状的纯数据构造（测试用）。"""
    return {
        "exergy": exergy,
        "supply_by_source": supply,
        "cost_cny": cost,
        "status": status,
    }


def test_same_solution_summary_hand_computed() -> None:
    """同解对照汇总：eta_ex/占比透传、cost_delta 符号（ON 更约束 → ≥0）、
    分源出力汇总。"""
    base = _tiny_inputs()
    on = _side_record(exergy_accounting(**base), base["supply_by_source"], 110.0)
    off = _side_record(exergy_accounting(**base), base["supply_by_source"], 100.0)
    out = same_solution_summary(on, off)
    # eta_ex 与记账同源（四舍五入 4 位）
    assert out["eta_ex_on"] == round(on["exergy"]["eta_ex"], 4)
    assert out["eta_ex_off"] == round(off["exergy"]["eta_ex"], 4)
    # 分品位效率透传：high = 8×f / 10×f = 0.8（coal 供高温）；low 夹逼到 1.0
    assert out["by_grade_on"] == {
        "high": pytest.approx(0.8), "medium": 0.0, "low": 1.0,
    }
    assert out["high_grade_share_on"] == 0.5
    # cost_delta_operation_pct = (cost_on − cost_off)/cost_off × 100
    assert out["cost_delta_operation_pct"] == 10.0
    assert out["operation_cost_cny_on"] == 110.0
    assert out["operation_status"] == {"on": "optimal", "off": "optimal"}
    # 分源出力汇总（2 时步 × 5 MW = 10 MWh）
    assert out["source_output_mwh"]["coal_chp"] == {"on": 10.0, "off": 10.0}
    assert out["source_output_mwh"]["air_source_hp"] == {"on": 10.0, "off": 10.0}
    # 输出侧由需求决定——两侧记账相同输入 → 输出总量相同
    assert out["output_total_mwh_on"] == out["output_total_mwh_off"]
    # mechanism_note 占位 None（Phase C 事后数据驱动填写）
    assert out["mechanism_note"] is None


def test_same_solution_summary_zero_cost_off() -> None:
    """off 侧运行成本为 0 → cost_delta None（除零守卫）。"""
    base = _tiny_inputs()
    on = _side_record(exergy_accounting(**base), base["supply_by_source"], 10.0)
    off = _side_record(exergy_accounting(**base), base["supply_by_source"], 0.0)
    out = same_solution_summary(on, off)
    assert out["cost_delta_operation_pct"] is None


def test_same_solution_summary_missing_source() -> None:
    """一侧缺某源 → 分源汇总该源按 0 补位（两侧并集）。"""
    base = _tiny_inputs()
    off_inputs = dict(base)
    off_inputs["supply_by_source"] = {"air_source_hp": [5.0, 5.0]}  # 无 coal_chp
    on = _side_record(exergy_accounting(**base), base["supply_by_source"], 110.0)
    off = _side_record(
        exergy_accounting(**off_inputs), off_inputs["supply_by_source"], 100.0,
    )
    out = same_solution_summary(on, off)
    assert out["source_output_mwh"]["coal_chp"] == {"on": 10.0, "off": 0.0}


def test_aux_op_names_peak_day_aux_same_grade() -> None:
    """Fix 1 回归：峰值日辅助 LP 约束列表 = op 语义剔除 pipe_flow/
    storage_dynamics ± cascade——off 变体辅助 LP 与 ③ 同级约束口径。
    """
    names_on = _aux_op_names(with_cascade=True)
    names_off = _aux_op_names(with_cascade=False)
    # op 语义剔除（与 investment._peak_day_flows ② 同口径）
    assert "pipe_flow" not in names_on
    assert "storage_dynamics" not in names_on
    # on = 生产口径（保留 cascade）；off = 剔除 cascade，其余完全一致
    assert "cascade" in names_on
    assert "cascade" not in names_off
    assert len(names_off) == len(names_on) - 1
    assert set(names_off) == set(names_on) - {"cascade"}


# =============================================================================
# 品位分配追踪（grade_matching）——exergy 记账升级
# =============================================================================


def _grade_kwargs() -> dict:
    """与 _tiny_inputs 同源：coal 高品位 90°C [5,5]、hp 低温 55°C [5,5]；
    demand_high [4,4]、demand_low [6,6]；进口热 2 MWh。"""
    return {
        "supply_by_source": {
            "coal_chp": [5.0, 5.0],
            "air_source_hp": [5.0, 5.0],
        },
        "source_t_max": {"coal_chp": 90.0, "air_source_hp": 55.0},
        "demand_high": [4.0, 4.0],
        "demand_low": [6.0, 6.0],
        "t_ambient": [0.0, 0.0],
        "transfers_in_mwh": 2.0,
    }


def test_grade_matching_on_hand_computed() -> None:
    """ON 侧（x_high_grade 可观测）：覆盖率/级联利用率/余热/误配手算。

    served_high=6：覆盖率 6/8=0.75；级联利用率 6/10=0.6；余热 4 MWh；
    低温缺口 max(0, 12−10−2)=0 → 余热利用率 0（缺口已由中低品位源+进口
    覆盖，余热无可对照的必需第二级用途）；误配 0（约束 (1') 结构保证）。
    """
    out = grade_matching_metrics(
        **_grade_kwargs(),
        x_high_grade_total=6.0,
        x_high_grade_by_source={"coal_chp": [3.0, 3.0]},
    )
    assert out["high_grade_sources"] == ["coal_chp"]
    assert out["high_grade_output_mwh"] == 10.0
    assert out["medium_low_output_mwh"] == 10.0
    assert out["demand_high_total_mwh"] == 8.0
    assert out["demand_low_total_mwh"] == 12.0
    assert out["low_demand_gap_mwh"] == 0.0
    assert out["high_grade_coverage"] == pytest.approx(0.75)
    assert out["cascade_utilization"] == pytest.approx(0.6)
    assert out["residual_mwh"] == pytest.approx(4.0)
    assert out["residual_utilization"] == 0.0
    assert out["mismatch_mwh"] == 0.0


def test_grade_matching_on_residual_fills_gap() -> None:
    """低温缺口 > 0 时余热利用率 = 缺口/余热（对照 demand_low 缺口）。"""
    kwargs = _grade_kwargs()
    kwargs["transfers_in_mwh"] = 0.0
    out = grade_matching_metrics(
        **kwargs,
        x_high_grade_total=8.0,
        x_high_grade_by_source={"coal_chp": [4.0, 4.0]},
    )
    assert out["high_grade_coverage"] == pytest.approx(1.0)
    assert out["cascade_utilization"] == pytest.approx(0.8)
    assert out["residual_mwh"] == pytest.approx(2.0)
    # 缺口 = 12 − 10 − 0 = 2 → 余热 2 MWh 全为必需第二级用途
    assert out["low_demand_gap_mwh"] == pytest.approx(2.0)
    assert out["residual_utilization"] == pytest.approx(1.0)
    assert out["mismatch_mwh"] == 0.0


def test_grade_matching_off_bounds() -> None:
    """OFF 侧无分配变量：覆盖率/级联利用率不可观测 → None + 最优情形上限；
    误配给硬下界（最优分配下仍被迫由中低品位源供高温的量）。"""
    out = grade_matching_metrics(**_grade_kwargs(), x_high_grade_total=None)
    assert out["high_grade_coverage"] is None
    assert out["high_grade_coverage_cap"] == pytest.approx(1.0)  # 高品位出力 10 ≥ 高温需求 8
    assert out["cascade_utilization"] is None
    assert out["cascade_utilization_cap"] == pytest.approx(0.8)  # 8/10
    assert out["residual_mwh"] is None
    assert out["residual_cap_mwh"] == pytest.approx(2.0)  # 10 − 8
    assert out["residual_utilization"] is None
    # 下界 = max(0, 8 − 10 − 2) = 0（进口 2 已可补齐缺口）
    assert out["mismatch_mwh"] == 0.0


def test_grade_matching_off_forced_mismatch() -> None:
    """高品位出力不足 → OFF 误配下界 > 0（即使最优分配也违反梯级语义）。"""
    kwargs = _grade_kwargs()
    kwargs["supply_by_source"] = {"coal_chp": [1.5, 1.5], "air_source_hp": [8.5, 8.5]}
    kwargs["transfers_in_mwh"] = 0.0
    out = grade_matching_metrics(**kwargs, x_high_grade_total=None)
    assert out["high_grade_output_mwh"] == pytest.approx(3.0)
    assert out["high_grade_coverage_cap"] == pytest.approx(0.375)  # 3/8
    assert out["residual_cap_mwh"] == 0.0  # 3 < 8 → 无余热
    assert out["mismatch_mwh"] == pytest.approx(5.0)  # 8 − 3 − 0


def test_grade_matching_no_high_output_guards() -> None:
    """无高品位源出力 → 除零守卫（利用率 0/None 而非崩溃）。"""
    kwargs = _grade_kwargs()
    kwargs["supply_by_source"] = {"air_source_hp": [5.0, 5.0]}
    kwargs["source_t_max"] = {"air_source_hp": 55.0}
    kwargs["transfers_in_mwh"] = 0.0
    on = grade_matching_metrics(
        **kwargs, x_high_grade_total=0.0, x_high_grade_by_source={}
    )
    assert on["high_grade_output_mwh"] == 0.0
    assert on["cascade_utilization"] == 0.0
    assert on["high_grade_coverage"] == 0.0
    assert on["residual_mwh"] == 0.0
    off = grade_matching_metrics(**kwargs, x_high_grade_total=None)
    assert off["cascade_utilization_cap"] is None
    assert off["mismatch_mwh"] == pytest.approx(8.0)  # 高温需求全由中低品位源供


def test_grade_matching_exergy_pair_flows() -> None:
    """源→需求对 exergy 流（x_high_grade 直接可算）：三段之和 = 输入总 exergy。

    卡诺因子（死态 0°C）：coal 90°C = 1−273.15/363.15；hp 55°C = 1−273.15/328.15。
    """
    out = grade_matching_metrics(
        **_grade_kwargs(),
        x_high_grade_total=6.0,
        x_high_grade_by_source={"coal_chp": [3.0, 3.0]},
    )
    pair = out["exergy_flow_by_pair"]
    carnot_coal = 1 - 273.15 / 363.15
    carnot_hp = 1 - 273.15 / 328.15
    # 输出四舍五入 2 位（JSON 落盘口径）
    assert pair["high_to_high_mwh"] == pytest.approx(
        round(6.0 * carnot_coal, 2), abs=1e-9
    )
    assert pair["high_to_low_mwh"] == pytest.approx(
        round(4.0 * carnot_coal, 2), abs=1e-9
    )
    assert pair["medium_low_to_low_mwh"] == pytest.approx(
        round(10.0 * carnot_hp, 2), abs=1e-9
    )
    total = (
        pair["high_to_high_mwh"]
        + pair["high_to_low_mwh"]
        + pair["medium_low_to_low_mwh"]
    )
    # 三段之和 = 输入总 exergy（显示值各自四舍五入 2 位 → 和与精确值差 ≤ 0.02）
    assert total == pytest.approx(10.0 * carnot_coal + 10.0 * carnot_hp, abs=0.02)
    # 品位匹配 exergy 占比 = 6×f_coal / (10×f_coal + 10×f_hp)（4 位）
    assert pair["high_to_high_share"] == pytest.approx(
        round((6.0 * carnot_coal) / (10.0 * carnot_coal + 10.0 * carnot_hp), 4),
        abs=1e-9,
    )
    # OFF 侧无分配 → pair 流 None
    off = grade_matching_metrics(**_grade_kwargs(), x_high_grade_total=None)
    assert off["exergy_flow_by_pair"] is None


def test_c6_forced_high_grade_share_hand_computed() -> None:
    """C6 供水温度可行域单独强制的覆盖率下限：t_req 超中低品位源最高温度
    时段的高温需求必由高品位源供（OFF 侧自然优先基线）。"""
    share = c6_forced_high_grade_share(
        t_req=[95.0, 70.0, 60.0],
        medium_low_t_max=[75.0, 55.0],
        demand_high_by_zone=[[4.0, 4.0, 4.0]],
    )
    # 输出四舍五入 4 位（JSON 落盘口径）
    assert share == pytest.approx(round(4.0 / 12.0, 4), abs=1e-9)  # 仅 t=0（95 > 75）
    # 分区温降 10°C → t=1（70+10=80 > 75）也被强制
    share2 = c6_forced_high_grade_share(
        t_req=[95.0, 70.0, 60.0],
        medium_low_t_max=[75.0, 55.0],
        demand_high_by_zone=[[4.0, 4.0, 4.0]],
        derating_by_zone=[10.0],
    )
    assert share2 == pytest.approx(round(8.0 / 12.0, 4), abs=1e-9)


def test_c6_forced_high_grade_share_zero_and_full() -> None:
    """全不强制（t_req ≤ 中品位最高温度）→ 0；全强制 → 1；多 zone 按需求加权。"""
    assert c6_forced_high_grade_share(
        t_req=[70.0, 60.0],
        medium_low_t_max=[75.0],
        demand_high_by_zone=[[4.0, 4.0]],
    ) == 0.0
    assert c6_forced_high_grade_share(
        t_req=[95.0, 100.0],
        medium_low_t_max=[75.0],
        demand_high_by_zone=[[4.0, 4.0]],
    ) == 1.0
    # 两 zone 加权：zone0 无温降仅 t=0 强制（4）；zone1 温降 10°C 全强制
    # （t0: 95+10>75，t1: 70+10>75 → 8）。forced = 12 / 16 = 0.75
    share = c6_forced_high_grade_share(
        t_req=[95.0, 70.0],
        medium_low_t_max=[75.0],
        demand_high_by_zone=[[4.0, 4.0], [4.0, 4.0]],
        derating_by_zone=[0.0, 10.0],
    )
    assert share == pytest.approx(round(12.0 / 16.0, 4), abs=1e-9)


def test_grade_matching_in_summary_passthrough() -> None:
    """same_solution 汇总透传 grade_matching 子块（on/off + 共享 c6_forced）。"""
    base = _tiny_inputs()
    gm_on = grade_matching_metrics(
        **_grade_kwargs(),
        x_high_grade_total=6.0,
        x_high_grade_by_source={"coal_chp": [3.0, 3.0]},
    )
    gm_on["c6_forced_coverage"] = 0.5
    gm_off = grade_matching_metrics(**_grade_kwargs(), x_high_grade_total=None)
    gm_off["c6_forced_coverage"] = 0.5
    on = _side_record(exergy_accounting(**base), base["supply_by_source"], 110.0)
    on["grade_matching"] = gm_on
    off = _side_record(exergy_accounting(**base), base["supply_by_source"], 100.0)
    off["grade_matching"] = gm_off
    out = same_solution_summary(on, off)
    gm = out["grade_matching"]
    assert gm["c6_forced_coverage"] == pytest.approx(0.5)
    assert gm["on"]["high_grade_coverage"] == pytest.approx(0.75)
    assert gm["on"]["cascade_utilization"] == pytest.approx(0.6)
    assert gm["off"]["high_grade_coverage"] is None
    assert gm["off"]["mismatch_mwh"] == 0.0


def test_same_solution_summary_without_grade_matching() -> None:
    """旧形状侧记录（无 grade_matching）→ 汇总省略该子块（向后兼容）。"""
    base = _tiny_inputs()
    on = _side_record(exergy_accounting(**base), base["supply_by_source"], 110.0)
    off = _side_record(exergy_accounting(**base), base["supply_by_source"], 100.0)
    out = same_solution_summary(on, off)
    assert "grade_matching" not in out


def test_build_mechanism_note_data_driven() -> None:
    """Phase C 机制说明：数据驱动拼装，含 ON 覆盖率/级联利用率/OFF 误配
    下界/C6 基线/运行成本代价。"""
    note = build_mechanism_note(
        on={
            "high_grade_coverage": 0.75,
            "cascade_utilization": 0.6,
            "residual_mwh": 4.0,
            "residual_utilization": 0.5,
            "mismatch_mwh": 0.0,
            "c6_forced_coverage": 0.4,
            "exergy_flow_by_pair": {"high_to_high_share": 0.45},
        },
        off={
            "high_grade_coverage_cap": 1.0,
            "mismatch_mwh": 0.0,
            "c6_forced_coverage": 0.4,
        },
        cost_delta_operation_pct=0.31,
    )
    assert "覆盖率 75.0%" in note
    assert "60.0%" in note
    assert "C6" in note
    assert "40.0%" in note
    assert "+0.31%" in note
    assert "0 MWh" in note
