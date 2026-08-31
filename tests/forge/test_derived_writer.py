"""thermanexus.forge.derived_writer — write_derived / _json_default 的测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from contracts.scenario import (
    ComfortConfig,
    EconomicParams,
    FuelPrices,
    HeatingSeason,
    HeatSourceSite,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    PipeDef,
    ScenarioMeta,
    ScenarioModel,
    SpatialConfig,
    TechnologyConfig,
    TemporalConfig,
    ZoneConfig,
)
from contracts.sim_spec import DerivedDesign
from thermanexus.forge.derived_writer import _json_default, write_derived
from thermasim.data.derived import load_derived

# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------


def _make_scenario() -> ScenarioModel:
    """构造一个含单个热源站的最小 ScenarioModel（直接构造，不经过 builder）。"""
    site = HeatSourceSite(
        id="site_zone1_gas",
        name="zone1 燃气锅炉站",
        technology="gas_boiler",
        max_capacity_mw=10.0,
    )
    zone = ZoneConfig(id="zone1", name="区域一")
    return ScenarioModel(
        meta=ScenarioMeta(id="scn", name="测试场景"),
        spatial=SpatialConfig(
            zones=[zone],
            network=NetworkConfig(
                pipes=[
                    PipeDef(from_zone="zone1", to_zone="zone1", length_m=100.0, diameter_mm=200.0),
                ],
            ),
            heat_source_sites=[site],
        ),
        temporal=TemporalConfig(
            heating_season=HeatingSeason(start="11-15", end="03-01"),
        ),
        comfort=ComfortConfig(),
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=356.0,
                biomass_CNY_per_MWh=300.0,
                coal_CNY_per_MWh=138.0,
            ),
            electricity_price_CNY_per_MWh=650.0,
            grid_emission_factor_tCO2_per_MWh=0.57,
        ),
        network_params=NetworkParams(),
        technologies=TechnologyConfig(sources={}, storage={}),
        optimization=OptimizationConfig(),
    )


@pytest.fixture
def scenario() -> ScenarioModel:
    return _make_scenario()


# ---------------------------------------------------------------------------
# 测试
# ---------------------------------------------------------------------------


class TestWriteDerived:
    def test_write_derived_creates_four_json_files(
        self, scenario: ScenarioModel, tmp_path: Path,
    ) -> None:
        out = write_derived(scenario, {"site_zone1_gas": 5.0}, tmp_path)

        assert out == tmp_path
        for name in ("sources.json", "pipes.json", "storage.json", "network.json"):
            assert (tmp_path / name).is_file(), f"{name} 未生成"

        # 均为合法 JSON
        for name in ("sources.json", "pipes.json", "storage.json", "network.json"):
            with open(tmp_path / name, encoding="utf-8") as f:
                json.load(f)

        # sources.json 至少一条热源
        with open(tmp_path / "sources.json", encoding="utf-8") as f:
            sources = json.load(f)
        assert isinstance(sources, list)
        assert len(sources) >= 1

    def test_write_derived_roundtrip_with_load_derived(
        self, scenario: ScenarioModel, tmp_path: Path,
    ) -> None:
        derived_dir = tmp_path / "scn"
        write_derived(scenario, {"site_zone1_gas": 5.0}, derived_dir)

        loaded = load_derived("scn", derived_root=tmp_path)
        assert isinstance(loaded, DerivedDesign)
        assert loaded.scenario_id == "scn"
        # 单热源站 → 读回一条 source
        assert len(loaded.sources) == 1
        assert loaded.sources[0].capacity_MW == pytest.approx(5.0)

    def test_write_derived_out_dir_exists(self, scenario: ScenarioModel, tmp_path: Path) -> None:
        # 两次写入同一目录，exist_ok=True 路径不报错
        write_derived(scenario, {"site_zone1_gas": 5.0}, tmp_path)
        out2 = write_derived(scenario, {"site_zone1_gas": 7.5}, tmp_path)

        assert out2 == tmp_path
        with open(tmp_path / "sources.json", encoding="utf-8") as f:
            sources = json.load(f)
        assert sources[0]["capacity_MW"] == pytest.approx(7.5)


class TestJsonDefault:
    def test_json_default_model_dump(self) -> None:
        obj = HeatSourceSite(id="s1", name="站", technology="gas_boiler", max_capacity_mw=10.0)
        result = _json_default(obj)
        assert result == obj.model_dump()
        assert isinstance(result, dict)

    def test_json_default_raises_on_plain_object(self) -> None:
        with pytest.raises(TypeError):
            _json_default(object())

        with pytest.raises(TypeError):
            _json_default({"not": "having_model_dump"})
