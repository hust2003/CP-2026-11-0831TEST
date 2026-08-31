"""供热季系统能流聚合测试（S11 T1）——能流数据契约钉死。

守恒公式（C2 节点流平衡的季节总合，``_thermal_balance.py`` 语义）：

    Σ源出力 = Σ需求送达 + Σ管损 + Σ换热站损 + Σ储净充

其中 需求送达 = 需求参数 + C7 建筑热动态修正（UA + 热惯性，舒适约束激活时）；
储净充 = Σ充 − Σ放（正值 = 净充电，需源侧额外供给）。

所有数字手工构造并满足 C2（见各测试内注释）。
"""

import pytest

from thermanexus.analysis.energy_flow import (
    EnergyFlowInput,
    aggregate_energy_flow,
    energy_flow_metrics,
)


def _consistent_example() -> EnergyFlowInput:
    """两分区手工守恒样例（C2 逐区核验）：

    z0：源 1500+330=1830；出发 q⁺=300（全额）+ 管损 30 → 1500 需求 ✓
    z1：到达 300×(1−0.05)=285 + 源 65 + 储净放 50 → 400 需求 ✓
    全局：1895 = 1900 + 30 + 15 − 50 ✓（储净充 = −50）
    """
    return EnergyFlowInput(
        source_output_mwh={
            "gas_chp": {"z0": 1500.0, "z1": 65.0},
            "coal_boiler": {"z0": 330.0},
        },
        demand_mwh={"z0": 1500.0, "z1": 400.0},
        pipe_flow_mwh={
            "p0": {"plus": 300.0, "minus": 0.0, "pump_elec": 6.0},
        },
        pipe_from_zone={"p0": "z0"},
        pipe_to_zone={"p0": "z1"},
        pipe_loss_mwh={"p0": 30.0},
        substation_loss_factor={"z0": 0.0, "z1": 0.05},
        storage_charge_mwh={"sto0": {"z1": 100.0}},
        storage_discharge_mwh={"sto0": {"z1": 150.0}},
    )


class TestConservation:
    def test_energy_flow_aggregation_conserves(self):
        """守恒断言钉死：Σ源出力 = Σ需求 + Σ管损 + Σ换热站损 + Σ储净充。"""
        summary = aggregate_energy_flow(_consistent_example())
        assert summary.totals.source_mwh == pytest.approx(1895.0)
        assert summary.totals.demand_mwh == pytest.approx(1900.0)
        assert summary.totals.pipe_loss_mwh == pytest.approx(30.0)
        assert summary.totals.substation_loss_mwh == pytest.approx(15.0)
        assert summary.totals.storage_net_mwh == pytest.approx(50.0)  # 净放
        assert summary.totals.storage_charge_mwh == pytest.approx(100.0)
        assert summary.totals.storage_discharge_mwh == pytest.approx(150.0)
        assert summary.totals.pump_elec_mwh == pytest.approx(6.0)
        # 守恒：源 = 需求 + 管损 + 换热站损 + (充 − 放)
        assert summary.totals.residual_mwh == pytest.approx(0.0, abs=1e-9)
        assert summary.conservation.balanced is True
        assert summary.conservation.residual_mwh == pytest.approx(0.0, abs=1e-9)

    def test_conservation_detects_imbalance(self):
        """需求被篡改 → 残差非零、balanced=False。"""
        data = _consistent_example()
        data.demand_mwh = {"z0": 1600.0, "z1": 400.0}
        summary = aggregate_energy_flow(data)
        assert summary.totals.residual_mwh == pytest.approx(-100.0)
        assert summary.conservation.balanced is False

    def test_conservation_without_network(self):
        """无管段（单 zone）——管/换热站损空集，守恒仍成立。"""
        data = EnergyFlowInput(
            source_output_mwh={"gas_chp": {"z0": 2000.0}},
            demand_mwh={"z0": 2000.0},
        )
        summary = aggregate_energy_flow(data)
        assert summary.totals.source_mwh == pytest.approx(2000.0)
        assert summary.pipes == {}
        assert summary.substation_loss == {}
        assert summary.conservation.balanced is True
        assert summary.totals.pump_elec_mwh == 0.0

    def test_conservation_with_building_dynamics(self):
        """C7 建筑热动态修正并入需求送达——修正后守恒成立。

        z0 修正 −5：C2 原式源侧须降 5（1830 → 1825）保持约束成立：
        1825 − 300 − 30 = 1495 = 1500 参数 + (−5) 修正。
        """
        data = _consistent_example()
        data.building_dynamics_mwh = {"z0": -5.0}
        data.source_output_mwh = {
            "gas_chp": {"z0": 1495.0, "z1": 65.0},
            "coal_boiler": {"z0": 330.0},
        }
        summary = aggregate_energy_flow(data)
        assert summary.demand["z0"] == pytest.approx(1495.0)
        assert summary.totals.demand_mwh == pytest.approx(1895.0)
        assert summary.totals.source_mwh == pytest.approx(1890.0)
        assert summary.totals.residual_mwh == pytest.approx(0.0, abs=1e-9)
        assert summary.conservation.balanced is True

    def test_conservation_with_reverse_flow(self):
        """反向流（q⁻）在 src 端折换热站损——守恒仍成立。

        逐区 C2 核验（管损 30 为管常数，不分方向）：
        z0：1830 + 到达 100×(1−0) − 出发 300 − 管损 30 = 1600 需求 ✓
        z1：到达 300×(1−0.05) − 出发 100 + 源 65 + 储净放 50 = 300 需求 ✓
        全局：1895 = 1900 + 30 + 15 − 50 ✓
        """
        data = _consistent_example()
        data.pipe_flow_mwh = {
            "p0": {"plus": 300.0, "minus": 100.0, "pump_elec": 8.0},
        }
        data.demand_mwh = {"z0": 1600.0, "z1": 300.0}
        summary = aggregate_energy_flow(data)
        assert summary.substation_loss == {"z1": 15.0}
        assert summary.totals.residual_mwh == pytest.approx(0.0, abs=1e-9)
        assert summary.conservation.balanced is True

    def test_custom_tolerance(self):
        """tolerance_mwh 参数控制 balanced 判定阈值。"""
        data = _consistent_example()
        data.demand_mwh = {"z0": 1505.0, "z1": 400.0}
        summary = aggregate_energy_flow(data, tolerance_mwh=10.0)
        assert summary.conservation.balanced is True
        strict = aggregate_energy_flow(data, tolerance_mwh=1e-3)
        assert strict.conservation.balanced is False


class TestSections:
    def test_energy_flow_sections(self):
        """分段：源（按类型）/管段/需求（按 zone）/储（充放净）/损失（三类）。"""
        summary = aggregate_energy_flow(_consistent_example())
        # 源：按 source → zone
        assert summary.sources["gas_chp"] == pytest.approx(
            {"z0": 1500.0, "z1": 65.0}
        )
        assert summary.sources["coal_boiler"] == pytest.approx({"z0": 330.0})
        # 需求：按 zone（含修正）
        assert summary.demand == pytest.approx({"z0": 1500.0, "z1": 400.0})
        # 管段：from/to/plus/minus/loss/pump_elec
        pipe = summary.pipes["p0"]
        assert pipe["from_zone"] == "z0"
        assert pipe["to_zone"] == "z1"
        assert pipe["plus_mwh"] == pytest.approx(300.0)
        assert pipe["minus_mwh"] == pytest.approx(0.0)
        assert pipe["loss_mwh"] == pytest.approx(30.0)
        assert pipe["pump_elec_mwh"] == pytest.approx(6.0)
        # 换热站损：按 zone（sl × 毛到达）
        assert summary.substation_loss == pytest.approx({"z1": 15.0})
        # 储：充放净
        assert summary.storage == {"sto0": {"z1": 50.0}}
        assert summary.storage["sto0"]["z1"] == pytest.approx(50.0)

    def test_substation_loss_scales_with_sl(self):
        """sl=0 时换热站损为零；sl>0 只折到达端。"""
        data = _consistent_example()
        data.substation_loss_factor = {"z0": 0.0, "z1": 0.0}
        summary = aggregate_energy_flow(data)
        assert summary.substation_loss == {}
        # z1 到达不折 → 需求送达需调整（285 → 300）
        data.demand_mwh = {"z0": 1500.0, "z1": 415.0}
        summary = aggregate_energy_flow(data)
        assert summary.totals.residual_mwh == pytest.approx(0.0, abs=1e-9)
        assert summary.conservation.balanced is True

    def test_pump_elec_without_flow(self):
        """无管段时 pump 总耗为零。"""
        data = EnergyFlowInput(
            source_output_mwh={"gas_chp": {"z0": 100.0}},
            demand_mwh={"z0": 100.0},
        )
        summary = aggregate_energy_flow(data)
        assert summary.totals.pump_elec_mwh == 0.0


class TestMetrics:
    def test_energy_flow_metrics(self):
        """效率指标手算值（源 1895 / 管损 30 / 换热站损 15 / 泵耗 6）。"""
        metrics = energy_flow_metrics(_consistent_example())
        assert metrics["delivery_efficiency"] == pytest.approx(
            1 - (30.0 + 15.0) / 1895.0
        )
        assert metrics["system_efficiency"] == pytest.approx(1900.0 / 1895.0)
        assert metrics["network_loss_rate"] == pytest.approx(30.0 / 1895.0)
        assert metrics["substation_loss_rate"] == pytest.approx(15.0 / 1895.0)
        assert metrics["pump_energy_rate"] == pytest.approx(6.0 / 1895.0)
        assert metrics["storage_cycle_mwh"] == pytest.approx(150.0)

    def test_metrics_zero_source_guarded(self):
        """源出力为零时不除零。"""
        data = EnergyFlowInput(source_output_mwh={}, demand_mwh={"z0": 0.0})
        metrics = energy_flow_metrics(data)
        assert metrics["delivery_efficiency"] == 0.0
        assert metrics["network_loss_rate"] == 0.0
