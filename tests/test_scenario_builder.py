"""Tests for scenario_builder: composer → ScenarioModel bridge."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from contracts.archetypes import ARCHETYPES
from contracts.physical import BuildingRecord
from contracts.scenario import PipeDef
from thermanexus.forge import SingleZoneBuilder, build_scenario_from_composer

# Real-city tests need the composer matrix output (.npz, gitignored
# data/composed/).  Skip on checkouts where 西安 has not been composed or the
# matrix step failed — meta.json alone is not sufficient.
_HAS_XIAN_COMPOSED = (
    Path(__file__).resolve().parent.parent
    / "data" / "composed" / "city" / "西安" / "西安.npz"
).exists()

# Synthetic but representative: 4 building types, all heated, known eras.
def _make_buildings() -> list[BuildingRecord]:
    return [
        BuildingRecord(
            building_id=1, building_type="residential", era="pre-1980",
            floor_area_m2=120.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95, centroid_lat=34.27, is_heated=True,
        ),
        BuildingRecord(
            building_id=2, building_type="residential", era="post-2015",
            floor_area_m2=90.0, footprint_area_m2=30.0, n_floors=6,
            centroid_lon=108.96, centroid_lat=34.28, is_heated=True,
        ),
        BuildingRecord(
            building_id=3, building_type="commercial", era=None,
            floor_area_m2=5000.0, footprint_area_m2=1200.0, n_floors=8,
            centroid_lon=108.94, centroid_lat=34.26, is_heated=True,
        ),
        BuildingRecord(
            building_id=4, building_type="industrial", era="2001-2015",
            floor_area_m2=8000.0, footprint_area_m2=4000.0, n_floors=2,
            centroid_lon=108.93, centroid_lat=34.25, is_heated=True,
        ),
    ]


def test_single_zone_builds_valid_model(tmp_path: Path) -> None:
    """Single-zone MVP: synthetic buildings → valid ScenarioModel."""
    buildings = _make_buildings()
    meta = {
        "city": "西安",
        "climate_zone": "2",
        "energy_prices": {
            "city": "西安",
            "electricity_tou_8760h": None,
            "electricity_flat": 650.0,
            "electricity_tou_ratio": None,
            "gas_price_CNY_per_MWh": 356.0,
            "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "source_note": "test",
        },
    }
    defaults_yaml = "data/config/scenario_defaults.yaml"

    builder = SingleZoneBuilder(defaults_yaml=defaults_yaml)
    model = builder.build(city="西安", buildings=buildings, meta=meta)

    # ScenarioModel validates required fields on construction
    assert model.meta.id == "xian-001"
    assert len(model.spatial.zones) == 1
    archetype_types = {a.type for a in model.spatial.zones[0].building_archetypes}
    # All mapped types must be valid ARCHETYPES keys
    assert archetype_types.issubset(set(ARCHETYPES.keys()))
    # residential era="pre-1980" → heavy, post-2015 → light → 2 residential keys present
    assert "residential_heavy" in archetype_types
    assert "residential_light" in archetype_types
    # Economic required fields present (Pydantic would have raised otherwise)
    assert model.economic.discount_rate == 0.05
    assert model.economic.fuel_prices.coal_CNY_per_MWh == 138.0
    assert model.economic.electricity_price_CNY_per_MWh == 650.0
    assert model.economic.grid_emission_factor_tCO2_per_MWh == 0.5817
    # Carbon price now YAML-configurable with non-zero default (spec §5 D1).
    # 80.0 CNY/tCO2 is the 2025-26 全国碳市场均价 fallback.
    assert model.economic.carbon_price_CNY_per_tCO2 == 80.0
    # Temporal
    assert model.temporal.heating_season.start == "11-01"
    assert model.temporal.n_typical_days == 12
    # Network empty (single-zone MVP)
    assert model.spatial.network.pipes == []


def test_unmapped_type_warns_and_falls_back(caplog) -> None:
    """Unknown building_type should warn + fall back to commercial."""
    from thermanexus.forge import SingleZoneBuilder

    rec = BuildingRecord(
        building_id=99, building_type="church", era=None,
        floor_area_m2=300.0, footprint_area_m2=200.0, n_floors=1,
        centroid_lon=108.95, centroid_lat=34.27, is_heated=True,
    )
    meta = {
        "city": "西安", "climate_zone": "2",
        "energy_prices": {"city": "西安", "electricity_flat": 650.0,
            "gas_price_CNY_per_MWh": 356.0, "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None, "electricity_tou_8760h": None,
            "electricity_tou_ratio": None, "source_note": "t"},
    }
    with caplog.at_level(logging.WARNING):
        model = SingleZoneBuilder().build(city="西安", buildings=[rec], meta=meta)
    # Warning must mention the unknown type
    assert any("church" in r.message for r in caplog.records), \
        f"Expected warning mentioning 'church', got: {[r.message for r in caplog.records]}"
    # Must fall back to commercial
    archetypes = model.spatial.zones[0].building_archetypes
    assert len(archetypes) == 1
    assert archetypes[0].type == "commercial"


def test_unheated_excluded() -> None:
    """Buildings with is_heated=False must not contribute to aggregation."""
    from thermanexus.forge import SingleZoneBuilder

    buildings = _make_buildings() + [
        BuildingRecord(
            building_id=5, building_type="residential", era="post-2015",
            floor_area_m2=9999.0, footprint_area_m2=30.0, n_floors=6,
            centroid_lon=108.96, centroid_lat=34.28,
            is_heated=False,  # must be excluded
        ),
    ]
    meta = {
        "city": "西安", "climate_zone": "2",
        "energy_prices": {"city": "西安", "electricity_flat": 650.0,
            "gas_price_CNY_per_MWh": 356.0, "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None, "electricity_tou_8760h": None,
            "electricity_tou_ratio": None, "source_note": "t"},
    }
    model = SingleZoneBuilder().build(city="西安", buildings=buildings, meta=meta)
    total_area = sum(
        a.total_floor_area_m2 for a in model.spatial.zones[0].building_archetypes
    )
    # Heated buildings sum to 13210.0; the 9999.0 m² unheated building must
    # not be present.  Exact equality confirms heated-included, unheated-excluded.
    assert total_area == 13210.0, \
        f"Expected heated-only area 13210.0, got {total_area}"


def test_economic_uses_meta_over_yaml() -> None:
    """When meta provides a fuel price (gas=999), it must win over YAML default."""
    from thermanexus.forge import SingleZoneBuilder

    buildings = _make_buildings()
    meta = {
        "city": "西安", "climate_zone": "2",
        "energy_prices": {"city": "西安", "electricity_flat": 650.0,
            "gas_price_CNY_per_MWh": 999.0,   # meta override (YAML default is 300)
            "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None,
            "source_note": "t"},
    }
    model = SingleZoneBuilder().build(city="西安", buildings=buildings, meta=meta)
    assert model.economic.fuel_prices.natural_gas_CNY_per_MWh == 999.0


def test_southern_climate_zone_selects_southern_archetype() -> None:
    """A southern-zone city (zone=3) must map residential → southern_residential."""
    from thermanexus.forge import SingleZoneBuilder

    south = _make_buildings()
    meta = {
        "city": "武汉", "climate_zone": "3",
        "energy_prices": {"city": "武汉", "electricity_flat": 650.0,
            "gas_price_CNY_per_MWh": 356.0, "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None,
            "source_note": "t"},
    }
    model = SingleZoneBuilder().build(city="武汉", buildings=south, meta=meta)
    archetype_types = {a.type for a in model.spatial.zones[0].building_archetypes}
    assert "southern_residential" in archetype_types, \
        f"Expected southern_residential for zone=3, got: {archetype_types}"
    assert "residential_heavy" not in archetype_types


def test_electric_cost_zero_is_known_issue(tmp_path: Path) -> None:
    """carbon_price is now YAML-configurable with a NON-ZERO default.

    Historical context (the original "known issue"): carbon_price was
    hard-coded 0.0, which masked electric-tech emissions (no LCA data).
    That gap is resolved NOT by injecting a fake emission_factor (spec §1,
    rejected alternative) but by flipping carbon_price to a real non-zero
    default so the already-correct carbon-tax terms in
    ``objectives.build_cost_objective`` activate.

    This test guards BOTH:
      1. the YAML default is non-zero (not silently regressed back to 0.0), and
      2. the value is configurable (a custom YAML override is honored).
    """
    import yaml

    from thermanexus.forge import SingleZoneBuilder

    buildings = _make_buildings()
    meta = {
        "city": "西安", "climate_zone": "2",
        "energy_prices": {"city": "西安", "electricity_flat": 650.0,
            "gas_price_CNY_per_MWh": 356.0, "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None,
            "source_note": "t"},
    }

    # (1) Default YAML -> non-zero carbon price.
    model = SingleZoneBuilder().build(city="西安", buildings=buildings, meta=meta)
    assert model.economic.carbon_price_CNY_per_tCO2 != 0.0, (
        "carbon_price default must be non-zero to activate carbon-tax terms"
    )
    assert model.economic.carbon_price_CNY_per_tCO2 == 80.0

    # (2) A custom YAML override is honored -> proves it is a user-facing
    #     knob, not a new hard-coded constant.  Use an isolated temp YAML.
    defaults = yaml.safe_load(
        Path("data/config/scenario_defaults.yaml").read_text(encoding="utf-8")
    )
    defaults["carbon_price_CNY_per_tCO2"] = 0.0
    custom_path = tmp_path / "custom_defaults.yaml"
    custom_path.write_text(yaml.safe_dump(defaults), encoding="utf-8")
    model_zero = SingleZoneBuilder(defaults_yaml=custom_path).build(
        city="西安", buildings=buildings, meta=meta)
    assert model_zero.economic.carbon_price_CNY_per_tCO2 == 0.0, (
        "carbon_price must be overridable via scenario_defaults.yaml"
    )


@pytest.mark.integration
@pytest.mark.skipif(not _HAS_XIAN_COMPOSED, reason="composer output for 西安 not present")
def test_xi_an_end_to_end() -> None:
    """Real 西安 gpkg → ScenarioModel → write JSON → optimize pipeline.

    Validates the full chain composer-output → scenario_builder → optimize,
    including that the JSON is self-describing (validates as ScenarioModel)
    and that the optimiser returns a feasible, positive-objective solution.
    """
    from orchestration.core.planning import run_full_optimize_pipeline

    # 1. Build the scenario from real composer output (reads 243 MB gpkg)
    model = build_scenario_from_composer("西安")
    assert model.meta.id == "xian-001"
    assert len(model.spatial.zones) == 1  # single-zone MVP
    # station_id must thread through so the optim API resolves real (lat, lon)
    # instead of falling back to the hard-coded Beijing coordinate (40.0, 116.0)
    assert model.meta.station_id == 57048  # 秦都站
    total_area = sum(
        a.total_floor_area_m2 for a in model.spatial.zones[0].building_archetypes
    )
    assert total_area > 0.0

    # 2. Write the JSON next to the scenario (the pipeline loads it from
    #    _config_dir() / "{scenario_id}.json" = data/composed/xian-001.json).
    out_path = Path("data/derived/xian-001/scenario.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        model.model_dump_json(ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    assert out_path.exists()

    # 3. Run the full pipeline (build + solve investment LP on typical days).
    result = run_full_optimize_pipeline("xian-001")

    # 4. Assert outcome
    assert result["status"] == "optimal", (
        f"Pipeline did not reach optimal: status={result.get('status')}, "
        f"detail={result.get('detail', 'n/a')}"
    )
    assert result["objective"] > 0.0, "Expected positive objective for a real city"
    total_capacity = sum(
        cap
        for zone_capacities in result["capacities"].values()
        for cap in zone_capacities.values()
    )
    assert 0.0 < total_capacity < 1e9, f"Implausible total capacity: {total_capacity}"


@pytest.mark.integration
@pytest.mark.skipif(not _HAS_XIAN_COMPOSED, reason="composer output for 西安 not present")
def test_xi_an_carbon_reallocates_away_from_all_electric() -> None:
    """Success criterion (spec §5.5): with carbon_price=80, the Xi'an mix is
    no longer 100% electric_boiler.

    Before the fix, carbon_price=0 made electric_boiler artificially cheap
    (capex + electricity, no carbon cost) -> the solver picked it for 100% of
    capacity.  With carbon_price=80 the grid carbon term
    (``carbon_price * grid_ef * x_grid_import`` in objectives.py:137) now
    penalizes grid-electric sources, so some other source(s) must win on
    true capex+opex+carbon competition.
    """
    from orchestration.core.planning import run_full_optimize_pipeline

    model = build_scenario_from_composer("西安")
    # The builder must have picked up the non-zero default from YAML.
    assert model.economic.carbon_price_CNY_per_tCO2 == 80.0

    # Write the JSON (idempotent) so the pipeline can find xian-001.
    out_path = Path("data/derived/xian-001/scenario.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        model.model_dump_json(ensure_ascii=False, indent=2), encoding="utf-8")

    # Run the investment LP on typical days (same pipeline as the API).
    result = run_full_optimize_pipeline("xian-001")
    assert result["status"] == "optimal", (
        f"Expected optimal, got {result.get('status')}: {result.get('detail')}"
    )

    # API returns capacities as dict[tech_id, dict[zone_id, capacity_MW]]
    tech_caps = result["capacities"]
    flat: dict[str, float] = {
        tech: sum(zone_vals.values())
        for tech, zone_vals in tech_caps.items()
    }
    total = sum(flat.values())
    assert total > 0.0, "total capacity must be positive"
    elec = flat.get("electric_boiler", 0.0)
    # The key assertion: electric_boiler is NOT 100% of the mix.
    assert elec < total, (
        f"electric_boiler should no longer be 100% of capacity "
        f"(electric_boiler={elec:.2f}, total={total:.2f})"
    )
    # With correct MW-scale demand, coal_chp (lowest variable cost) is the
    # LP's natural choice even with carbon pricing.  The key success criterion
    # is that electric_boiler is NOT 100% — carbon pricing must diversify away
    # from pure grid-electric.  coal_chp winning is the expected outcome.
    active_sources = [t for t, c in flat.items() if c > 1e-3]
    assert "coal_chp" in active_sources, (
        f"Expected coal_chp to win with carbon pricing, got {active_sources}"
    )


def test_station_id_resolves_to_real_coordinates() -> None:
    """station_id → (lat, lon) must NOT fall back to Beijing (40.0, 116.0).

    Regression guard for the hard-coded-coordinate bug: the synthetic weather
    model is lat-sensitive, so a Beijing default mis-sizes demand for every
    non-Beijing city.
    """
    from thermanexus.data.station_registry import station_to_latlon

    # 西安 秦都站 57048 — real coordinate is ~34.4°N, 108.7°E
    resolved = station_to_latlon(57048)
    assert resolved is not None, "station 57048 missing from registry"
    lat, lon = resolved
    assert 33.0 < lat < 36.0, f"lat out of range for 西安: {lat}"
    assert 107.0 < lon < 110.0, f"lon out of range for 西安: {lon}"
    # Explicitly guard against the old Beijing default
    assert not (abs(lat - 40.0) < 0.01 and abs(lon - 116.0) < 0.01), (
        "station 57048 resolved to Beijing default — registry not consulted"
    )


def test_station_to_latlon_none_and_unknown() -> None:
    """None / unknown station_id must return None, not raise."""
    from thermanexus.data.station_registry import station_to_latlon

    assert station_to_latlon(None) is None
    assert station_to_latlon(99999999) is None


def test_multi_zone_partitions_by_zone_id() -> None:
    """MultiZoneBuilder groups buildings by zone_id into per-zone ZoneConfigs."""
    from contracts.scenario import PipeDef, ScenarioModel, ZoneConfig
    from thermanexus.forge import MultiZoneBuilder

    # 6 buildings across 3 zones, 2 archetypes.
    buildings = [
        BuildingRecord(
            building_id=i, building_type="residential", era="pre-1980",
            floor_area_m2=100.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95, centroid_lat=34.27,
            is_heated=True, zone_id=i % 3,
        )
        for i in range(6)
    ]
    meta = {"city": "TestCity", "climate_zone": "2", "energy_prices": {"city": "TestCity"}}
    builder = MultiZoneBuilder()
    model = builder.build(city="TestCity", buildings=buildings, meta=meta)

    assert isinstance(model, ScenarioModel)
    zones = model.spatial.zones
    assert len(zones) == 3, f"Expected 3 zones, got {len(zones)}"
    # Each zone should have exactly 2 buildings (one per the i%3 split).
    for z in zones:
        total = sum(a.count for a in z.building_archetypes)
        assert total == 2, f"Zone {z.id} has {total} buildings, expected 2"
    # zone ids are stringified ints.
    assert {z.id for z in zones} == {"0", "1", "2"}


def test_reuse_scoring_defaults_equal_in_built_scenario() -> None:
    """Built scenario must carry reuse_scoring equal weights 0.25 × 4.

    Top-level scenario-JSON keys follow the ScenarioModel root convention
    (snake_case, like ``legacy_network``/``substations``); the round-trip
    through ScenarioModel (what scenario_to_config does) must preserve the
    four weights.
    """
    import json

    from contracts import ScenarioModel
    from thermanexus.forge import SingleZoneBuilder

    meta = {
        "city": "西安", "climate_zone": "2",
        "energy_prices": {"city": "西安", "electricity_flat": 650.0,
            "gas_price_CNY_per_MWh": 356.0, "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None,
            "source_note": "t"},
    }
    model = SingleZoneBuilder().build(city="西安", buildings=_make_buildings(), meta=meta)
    rs = model.reuse_scoring
    assert rs.spatial_weight == 0.25
    assert rs.temporal_weight == 0.25
    assert rs.temperature_weight == 0.25
    assert rs.economic_weight == 0.25
    # Serialises into the scenario JSON and survives scenario_to_config's
    # ScenarioModel round-trip.
    dumped = json.loads(model.model_dump_json())
    assert dumped["reuse_scoring"] == {
        "spatial_weight": 0.25, "temporal_weight": 0.25,
        "temperature_weight": 0.25, "economic_weight": 0.25,
    }
    reloaded = ScenarioModel.model_validate(dumped)
    assert reloaded.reuse_scoring.spatial_weight == 0.25
    assert reloaded.reuse_scoring.economic_weight == 0.25


def test_reuse_scoring_meta_explicit_wins() -> None:
    """meta reuse_scoring must override the YAML equal-weight defaults."""
    from thermanexus.forge import SingleZoneBuilder

    meta = {
        "city": "西安", "climate_zone": "2",
        "energy_prices": {"city": "西安", "electricity_flat": 650.0,
            "gas_price_CNY_per_MWh": 356.0, "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None,
            "source_note": "t"},
        "reuse_scoring": {"spatialWeight": 0.5, "temporalWeight": 0.3,
            "temperatureWeight": 0.15, "economicWeight": 0.05},
    }
    model = SingleZoneBuilder().build(city="西安", buildings=_make_buildings(), meta=meta)
    assert model.reuse_scoring.spatial_weight == 0.5
    assert model.reuse_scoring.temporal_weight == 0.3
    assert model.reuse_scoring.temperature_weight == 0.15
    assert model.reuse_scoring.economic_weight == 0.05


def test_reuse_scoring_partial_meta_relative_normalisation() -> None:
    """meta 只设 spatialWeight → 其余维度按默认 0.25 参与，相对归一化。"""
    import json

    from contracts import ScenarioModel
    from thermanexus.optimization.reuse import _resolve_weights
    from thermanexus.forge import SingleZoneBuilder

    meta = {
        "city": "西安", "climate_zone": "2",
        "energy_prices": {"city": "西安", "electricity_flat": 650.0,
            "gas_price_CNY_per_MWh": 356.0, "coal_price_CNY_per_MWh": 138.0,
            "biomass_price_CNY_per_MWh": None,
            "electricity_tou_8760h": None, "electricity_tou_ratio": None,
            "source_note": "t"},
        "reuse_scoring": {"spatialWeight": 0.5},
    }
    model = SingleZoneBuilder().build(city="西安", buildings=_make_buildings(), meta=meta)
    rs = model.reuse_scoring
    assert rs.spatial_weight == 0.5
    assert rs.temporal_weight == 0.25  # 未设置 → 默认参与（与 _resolve_weights 一致）
    # 链式：build → JSON → ScenarioModel → _resolve_weights 相对归一化
    reloaded = ScenarioModel.model_validate(json.loads(model.model_dump_json()))
    w = _resolve_weights(reloaded)
    assert w["spatial"] == pytest.approx(0.5 / 1.25)
    assert w["temporal"] == pytest.approx(0.25 / 1.25)


def test_multi_zone_pipes_filter_valid_zones() -> None:
    """Only pipe_candidates whose endpoints both exist in zones are kept."""
    from contracts.scenario import PipeDef, ZoneConfig
    from thermanexus.forge import MultiZoneBuilder

    buildings = [
        BuildingRecord(
            building_id=i, building_type="residential", era="pre-1980",
            floor_area_m2=100.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95, centroid_lat=34.27,
            is_heated=True, zone_id=i % 2,
        )
        for i in range(4)
    ]
    meta = {"city": "TestCity", "climate_zone": "2", "energy_prices": {"city": "TestCity"}}
    candidates = [
        PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=300.0),  # valid
        PipeDef(from_zone="0", to_zone="99", length_m=500.0, diameter_mm=300.0),  # dropped
    ]
    builder = MultiZoneBuilder()
    model = builder.build(
        city="TestCity", buildings=buildings, meta=meta, pipe_candidates=candidates,
    )

    pipes = model.spatial.network.pipes
    assert len(pipes) == 1, f"Expected 1 valid pipe, got {len(pipes)}"
    assert pipes[0].from_zone == "0" and pipes[0].to_zone == "1"


@pytest.mark.integration
@pytest.mark.skipif(not _HAS_XIAN_COMPOSED, reason="composer output for 西安 not present")
def test_xi_an_multi_zone_end_to_end() -> None:
    """Real 西安 gpkg → MultiZoneBuilder → multi-zone LP → optimal.

    Validates the full Phase 2 data pipeline: composer writes zone_id +
    pipe_candidates, MultiZoneBuilder reads them, investment LP solves with
    >1 zone.
    """
    from orchestration.core.planning import run_full_optimize_pipeline
    from thermanexus.forge import MultiZoneBuilder, build_scenario_from_composer

    model = build_scenario_from_composer("西安", builder=MultiZoneBuilder)

    # Must have more than one zone for a genuine multi-zone scenario.
    zones = model.spatial.zones
    assert len(zones) > 1, f"Expected >1 zone for multi-zone, got {len(zones)}"

    # GBA 54-zone 世界（2026-08-11 重 compose）下 K12 投资 LP 超出测试
    # 默认 600s 求解预算——降为 K3（72h 典型日）保持"管线跑通 + 最优"的
    # 验证目的，规模可控（54-zone 的完整 K 求解归 profiling/benchmark 脚本）。
    model.temporal.n_typical_days = 3

    # Write JSON so the API pipeline can find it under its scenario_id.
    out_path = Path("data/derived/xian-001/scenario.json")
    out_path.write_text(
        model.model_dump_json(ensure_ascii=False, indent=2), encoding="utf-8",
    )

    # Investment LP on typical days.
    result = run_full_optimize_pipeline("xian-001")
    assert result["status"] == "optimal", (
        f"Expected optimal, got {result.get('status')}: {result.get('detail')}"
    )

    # Capacity must be spread over >1 zone (true multi-zone).
    # result["capacities"] is dict[tech_id, dict[zone_id, capacity_MW]].
    # With correct MW-scale demand, coal_chp (cheapest) wins in every zone.
    for tech, zone_vals in result["capacities"].items():
        n_active_zones = sum(1 for v in zone_vals.values() if v > 1e-3)
        assert n_active_zones > 1, (
            f"Expected {tech} capacity in >1 zone, got {n_active_zones}"
        )


def test_map_building_type_2001_2015_era() -> None:
    """2001-2015 中间年代：有 U 值时按阈值分轻重，无 U 值（npz 路径）恒判 light。

    该行为不依赖 ``u_wall_threshold - 0.1`` 哨兵——阈值配置为任意值时语义一致。
    """
    import types as _types

    from thermanexus.forge.scenario_builder import _map_building_type

    defaults = _types.SimpleNamespace(
        u_wall_threshold=0.8,
        heavy_eras=["pre-1980", "1980-2000"],
        light_eras=["post-2015"],
    )
    # u_wall 可用：按阈值分档
    assert (
        _map_building_type("residential", "2001-2015", defaults, u_wall=0.9)
        == "residential_heavy"
    )
    assert (
        _map_building_type("residential", "2001-2015", defaults, u_wall=0.5)
        == "residential_light"
    )
    # u_wall 缺失（npz 路径）：恒判 light，与阈值数值无关
    assert (
        _map_building_type("residential", "2001-2015", defaults, u_wall=None)
        == "residential_light"
    )
    # 阈值配置改变也不影响无 U 值时的判定
    defaults_loose = _types.SimpleNamespace(
        u_wall_threshold=0.5,
        heavy_eras=["pre-1980", "1980-2000"],
        light_eras=["post-2015"],
    )
    assert (
        _map_building_type("residential", "2001-2015", defaults_loose, u_wall=None)
        == "residential_light"
    )


# ---------------------------------------------------------------------------
# S2 T2 — PipeDef.delta_p_pa 字段与回填（spec §3.2）
# ---------------------------------------------------------------------------


def test_pipe_def_delta_p_pa_field_defaults_none() -> None:
    """字段落点钉死：PipeDef.delta_p_pa 存在且默认 None（旧 JSON 不受影响）。"""
    from contracts.scenario import PipeDef

    pipe = PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=300.0)
    assert "delta_p_pa" in PipeDef.model_fields
    assert pipe.delta_p_pa is None


def test_zone_config_cooling_building_archetypes_roundtrip() -> None:
    """方案 D：ZoneConfig.cooling_building_archetypes 字段 roundtrip——
    旧 JSON 无该字段 → 默认空列表（制冷需求生成回退既有行为）；新 JSON
    该字段解析为制冷能力原型集。"""
    import json

    from contracts.scenario import ZoneConfig

    old_json = json.dumps({
        "id": "z0", "name": "z0",
        "building_archetypes": [
            {"type": "commercial", "count": 2, "total_floor_area_m2": 2000.0},
        ],
    })
    zone = ZoneConfig.model_validate_json(old_json)
    assert zone.cooling_building_archetypes == []

    new_json = json.dumps({
        "id": "z0", "name": "z0",
        "building_archetypes": [],
        "cooling_building_archetypes": [
            {"type": "commercial", "count": 3, "total_floor_area_m2": 3000.0},
            {"type": "southern_commercial", "count": 1,
             "total_floor_area_m2": 500.0},
        ],
    })
    zone2 = ZoneConfig.model_validate_json(new_json)
    assert [
        (r.type, r.count, r.total_floor_area_m2)
        for r in zone2.cooling_building_archetypes
    ] == [("commercial", 3, 3000.0), ("southern_commercial", 1, 500.0)]
    # 供热集语义不受新字段影响
    assert zone2.building_archetypes == []


def test_old_scenario_json_without_delta_p_pa_parses() -> None:
    """旧 JSON（无 delta_p_pa 字段）经 ScenarioModel.model_validate 可解析。"""
    import json

    from contracts import ScenarioModel
    from contracts.scenario import PipeDef
    from thermanexus.forge import MultiZoneBuilder

    buildings = [
        BuildingRecord(
            building_id=i, building_type="residential", era="pre-1980",
            floor_area_m2=100.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95, centroid_lat=34.27,
            is_heated=True, zone_id=i % 2,
        )
        for i in range(4)
    ]
    meta = {"city": "TestCity", "climate_zone": "2", "energy_prices": {"city": "TestCity"}}
    candidates = [
        PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=300.0),
    ]
    model = MultiZoneBuilder().build(
        city="TestCity", buildings=buildings, meta=meta, pipe_candidates=candidates,
    )
    dumped = json.loads(model.model_dump_json())
    # 新构建的场景已回填 delta_p_pa——剥掉模拟旧 JSON（extra="ignore" 路径）
    for pipe in dumped["spatial"]["network"]["pipes"]:
        assert "delta_p_pa" in pipe, "build() 必须回填 delta_p_pa（初始管径口径）"
        del pipe["delta_p_pa"]
    reloaded = ScenarioModel.model_validate(dumped)
    assert reloaded.spatial.network.pipes[0].delta_p_pa is None


def test_backfill_delta_p_pa_initial_diameter_capacity_flow() -> None:
    """无投资解：ΔP = R(初始管径 v_max 容量流量)·L（与 S1 泵耗同口径，pp 原语手算）。"""
    from contracts import pipe_physics as pp
    from thermanexus.forge.scenario_builder import backfill_pipe_delta_p_pa

    pipe = PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=300.0)
    out = backfill_pipe_delta_p_pa([pipe], delta_t=30.0)
    d_m, v_max = 0.3, pp.v_max_dual_index(0.3)
    q_kg_s = pp.vel_cap_mw(d_m, v_max, delta_t=30.0) * 1e6 / (
        pp.CP_J_PER_KG_K * 30.0
    )
    expected = pp.specific_friction_pa_per_m(q_kg_s, d_m) * pipe.length_m
    assert out[0].delta_p_pa == pytest.approx(expected, rel=1e-12)
    # DN300 < 400 → 双指标 R≤300 限值口径：ΔP ≈ 300 Pa/m × L
    assert out[0].delta_p_pa == pytest.approx(300.0 * pipe.length_m, rel=1e-2)
    # model_copy 语义：输入管段不被就地修改
    assert pipe.delta_p_pa is None
    assert out[0].diameter_mm == 300.0 and out[0].from_zone == "0"


def test_backfill_delta_p_pa_investment_peak_flow() -> None:
    """投资解 w_p：d = diameter_for_flow_mm(w_p, v_max(初始管径)) → ΔP = R(峰值流量)·L。"""
    from contracts import pipe_physics as pp
    from thermanexus.forge.scenario_builder import backfill_pipe_delta_p_pa

    pipe = PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=300.0)
    out = backfill_pipe_delta_p_pa([pipe], delta_t=30.0, peak_flow_mw={0: 50.0})
    d_m = pp.diameter_for_flow_mm(50.0, pp.v_max_dual_index(0.3), delta_t=30.0) / 1000.0
    q_kg_s = 50.0 * 1e6 / (pp.CP_J_PER_KG_K * 30.0)
    expected = pp.specific_friction_pa_per_m(q_kg_s, d_m) * pipe.length_m
    assert out[0].delta_p_pa == pytest.approx(expected, rel=1e-12)

    # 未提供 w_p 的管段回退初始管径口径（两路径并存）
    other = PipeDef(from_zone="1", to_zone="2", length_m=500.0, diameter_mm=600.0)
    out2 = backfill_pipe_delta_p_pa([pipe, other], delta_t=30.0, peak_flow_mw={0: 50.0})
    d_m2, v_max2 = 0.6, pp.v_max_dual_index(0.6)
    q2 = pp.vel_cap_mw(d_m2, v_max2, delta_t=30.0) * 1e6 / (pp.CP_J_PER_KG_K * 30.0)
    assert out2[1].delta_p_pa == pytest.approx(
        pp.specific_friction_pa_per_m(q2, d_m2) * 500.0, rel=1e-12,
    )


def test_backfill_delta_p_pa_invested_diameter() -> None:
    """投资解管径 dict：ΔP = R(回填管径 v_max 容量流量)·L（与 S1 定径口径一致）。"""
    from contracts import pipe_physics as pp
    from thermanexus.forge.scenario_builder import backfill_pipe_delta_p_pa

    pipe = PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=300.0)
    out = backfill_pipe_delta_p_pa([pipe], delta_t=30.0, diameter_mm={0: 500.0})
    d_m, v_max = 0.5, pp.v_max_dual_index(0.5)
    q_kg_s = pp.vel_cap_mw(d_m, v_max, delta_t=30.0) * 1e6 / (pp.CP_J_PER_KG_K * 30.0)
    expected = pp.specific_friction_pa_per_m(q_kg_s, d_m) * pipe.length_m
    assert out[0].delta_p_pa == pytest.approx(expected, rel=1e-12)
    # 区分度：回填管径 500（v=3.5）≠ 初始管径 300（R≤300 反解）口径
    out_initial = backfill_pipe_delta_p_pa([pipe], delta_t=30.0)
    assert out[0].delta_p_pa != pytest.approx(out_initial[0].delta_p_pa)


def test_backfill_delta_p_pa_skips_incomputable() -> None:
    """管径 ≤ 0（待定径占位）或长度 ≤ 0 → 无法计算 → delta_p_pa 保持 None。"""
    from thermanexus.forge.scenario_builder import backfill_pipe_delta_p_pa

    unsized = PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=0.0)
    zero_len = PipeDef(from_zone="0", to_zone="1", length_m=0.0, diameter_mm=300.0)
    out = backfill_pipe_delta_p_pa([unsized, zero_len], delta_t=30.0)
    assert out[0].delta_p_pa is None
    assert out[1].delta_p_pa is None


def test_built_scenario_pipes_backfilled_from_initial_diameter() -> None:
    """MultiZoneBuilder 构建的场景：pipes 已按初始管径回填 delta_p_pa（重生成落盘口径）。"""
    from contracts import pipe_physics as pp
    from contracts.scenario import PipeDef
    from thermanexus.forge import MultiZoneBuilder

    buildings = [
        BuildingRecord(
            building_id=i, building_type="residential", era="pre-1980",
            floor_area_m2=100.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95, centroid_lat=34.27,
            is_heated=True, zone_id=i % 2,
        )
        for i in range(4)
    ]
    meta = {"city": "TestCity", "climate_zone": "2", "energy_prices": {"city": "TestCity"}}
    candidates = [
        PipeDef(from_zone="0", to_zone="1", length_m=1000.0, diameter_mm=300.0),
    ]
    model = MultiZoneBuilder().build(
        city="TestCity", buildings=buildings, meta=meta, pipe_candidates=candidates,
    )
    pipe = model.spatial.network.pipes[0]
    assert pipe.delta_p_pa is not None
    # 场景温度制度 ΔT = 75−45 = 30 K；DN300 → R≤300 反解口径
    d_m, v_max = 0.3, pp.v_max_dual_index(0.3)
    q_kg_s = pp.vel_cap_mw(d_m, v_max, delta_t=30.0) * 1e6 / (pp.CP_J_PER_KG_K * 30.0)
    assert pipe.delta_p_pa == pytest.approx(
        pp.specific_friction_pa_per_m(q_kg_s, d_m) * 1000.0, rel=1e-12,
    )

# ---------------------------------------------------------------------------
# Phase 3 — Three-level hierarchy (Station/Zone/Super-Zone)
# ---------------------------------------------------------------------------


def test_three_level_hierarchy_station_partition() -> None:
    """MultiZoneBuilder partitions buildings by station_id into StationDefs."""
    from contracts.scenario import StationDef, SuperZoneConfig
    from thermanexus.forge import MultiZoneBuilder

    # 6 buildings: 2 zones x 2 stations x 2 buildings (with one extra per zone).
    buildings = [
        BuildingRecord(
            building_id=i, building_type="residential", era="pre-1980",
            floor_area_m2=100.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95 + i * 0.01, centroid_lat=34.27 + i * 0.01,
            is_heated=True, zone_id=i % 2, station_id=(i // 2) % 2,
            super_zone_id=0,
        )
        for i in range(6)
    ]
    meta = {"city": "TestCity", "climate_zone": "2", "energy_prices": {"city": "TestCity"}}
    model = MultiZoneBuilder().build(city="TestCity", buildings=buildings, meta=meta)

    # 2 stations expected (station_id 0 and 1).
    stations = model.spatial.stations
    assert len(stations) == 2, f"Expected 2 stations, got {len(stations)}"
    assert all(isinstance(s, StationDef) for s in stations)
    assert {s.id for s in stations} == {"0", "1"}
    # Each station has a parent zone.
    for s in stations:
        assert s.zone_id in {"0", "1"}
        assert s.super_zone_id == "0"


def test_three_level_hierarchy_super_zone_aggregation() -> None:
    """MultiZoneBuilder aggregates zones into super-zones."""
    from contracts.scenario import SuperZoneConfig
    from thermanexus.forge import MultiZoneBuilder

    # 4 buildings across 2 zones, both in super_zone 0.
    buildings = [
        BuildingRecord(
            building_id=i, building_type="residential", era="pre-1980",
            floor_area_m2=100.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95, centroid_lat=34.27,
            is_heated=True, zone_id=i % 2, station_id=-1, super_zone_id=0,
        )
        for i in range(4)
    ]
    meta = {"city": "TestCity", "climate_zone": "2", "energy_prices": {"city": "TestCity"}}
    model = MultiZoneBuilder().build(city="TestCity", buildings=buildings, meta=meta)

    super_zones = model.spatial.super_zones
    assert len(super_zones) == 1, f"Expected 1 super-zone, got {len(super_zones)}"
    sz = super_zones[0]
    assert isinstance(sz, SuperZoneConfig)
    assert sz.id == "0"
    assert len(sz.zones) == 2  # both zones in this super-zone


def test_three_level_hierarchy_links_stations_to_zones() -> None:
    """Stations are linked into their parent zones via zone.stations."""
    from thermanexus.forge import MultiZoneBuilder

    # zone 0 -> station 0, zone 1 -> station 1.
    buildings = [
        BuildingRecord(
            building_id=i, building_type="residential", era="pre-1980",
            floor_area_m2=100.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95, centroid_lat=34.27,
            is_heated=True, zone_id=i % 2, station_id=i % 2, super_zone_id=0,
        )
        for i in range(4)
    ]
    meta = {"city": "TestCity", "climate_zone": "2", "energy_prices": {"city": "TestCity"}}
    model = MultiZoneBuilder().build(city="TestCity", buildings=buildings, meta=meta)

    zones = model.spatial.zones
    assert len(zones) == 2
    for z in zones:
        assert len(z.stations) == 1, f"Zone {z.id} has {len(z.stations)} stations"
        assert z.stations[0].zone_id == z.id


def test_backward_compat_legacy_compose_no_stations() -> None:
    """Legacy compose (all station_id == -1) produces empty stations/super_zones."""
    from thermanexus.forge import MultiZoneBuilder

    buildings = [
        BuildingRecord(
            building_id=i, building_type="residential", era="pre-1980",
            floor_area_m2=100.0, footprint_area_m2=40.0, n_floors=3,
            centroid_lon=108.95, centroid_lat=34.27,
            is_heated=True, zone_id=i % 2,  # station_id/super_zone_id default to -1
        )
        for i in range(4)
    ]
    meta = {"city": "TestCity", "climate_zone": "2", "energy_prices": {"city": "TestCity"}}
    model = MultiZoneBuilder().build(city="TestCity", buildings=buildings, meta=meta)

    # No stations or super-zones for legacy compose.
    assert model.spatial.stations == []
    assert model.spatial.super_zones == []
    # Zones still work as before.
    assert len(model.spatial.zones) == 2
    for z in model.spatial.zones:
        assert z.super_zone_id == ""
        assert z.stations == []


def test_backward_compat_old_scenario_json_loads() -> None:
    """Old scenario JSON (without stations/super_zones) still loads correctly."""
    import json

    from contracts import ScenarioModel

    # Minimal old-format JSON (no stations/super_zones in spatial).
    # Uses camelCase aliases (as the real JSON serialization produces).
    old_json = {
        "meta": {"id": "test-001", "name": "Test", "description": "", "tags": [],
                  "base_preset": "", "created": ""},
        "spatial": {
            "zones": [{"id": "z0", "name": "z0", "building_archetypes": []}],
            "network": {"pipes": []},
        },
        "temporal": {"heating_season": {"start": "11-15", "end": "03-01"},
                     "time_resolution_h": 1, "n_typical_days": 12},
        "comfort": {"t_min": 18.0, "t_max": 26.0, "indoor_setpoint_c": 20.0},
        "economic": {"discount_rate": 0.05,
                     "fuel_prices": {"natural_gas_CNY_per_MWh": 250.0,
                                    "biomass_CNY_per_MWh": 350.0,
                                    "coal_CNY_per_MWh": 500.0},
                     "electricity_price_CNY_per_MWh": 650.0,
                     "grid_emission_factor_tCO2_per_MWh": 0.581,
                     "carbon_price_CNY_per_tCO2": 80.0},
        "network_params": {}, "technologies": {"sources": {}, "storage": {}},
        "optimization": {},
        "building_stats": {},
        "reuse_scoring": {"spatial_weight": 0.25, "temporal_weight": 0.25,
                          "temperature_weight": 0.25, "economic_weight": 0.25},
    }
    model = ScenarioModel.model_validate(old_json)
    assert model.spatial.zones[0].id == "z0"
    assert model.spatial.stations == []
    assert model.spatial.super_zones == []
