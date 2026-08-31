"""Task 8 — forge 消费 legacy_meta.json。

Covers ``_load_legacy`` (optional-file loader) and the ``_apply_legacy``
hook that maps composer ``{city}_legacy_meta.json`` onto ScenarioModel
存量资产字段 (zone existing_sources / legacy_network / substations).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import numpy as np

from thermanexus.forge import MultiZoneBuilder, build_scenario_from_composer
from thermanexus.forge.scenario_builder import _load_legacy

LEGACY_DOC = {
    "city": "test_city",
    "network": {
        "pipes": [{"from": 0, "to": 1, "length_m": 3200.0,
                   "diameter_mm": 500.0, "max_capacity_mw": 380.0}],
        "max_heat_transfer_mw": 22000.0,
        "supply_temp_c": 95.0,
        "is_looped": True,
        "pipe_unit_cost_CNY_per_MW_m": None,
        "per_zone_remaining_capacity_mw": [182.3, 95.6],
    },
    "existing_sources": {"0": {"coal_chp": 320.5, "gas_boiler": 150.0}},
    "substations": [{"id": "sub_0_1", "zoneId": 0, "capacityMW": 18.2,
                     "isExisting": True, "replacementValueCNY": 3600000}],
    "calibration": {"source": "virtual", "assumptions": []},
}


def test_load_legacy_missing_returns_none(tmp_path):
    assert _load_legacy(tmp_path / "nope") is None


def test_load_legacy_parse(tmp_path):
    (tmp_path / "test_city").mkdir()
    (tmp_path / "test_city" / "test_city_legacy_meta.json").write_text(
        json.dumps(LEGACY_DOC), encoding="utf-8"
    )
    doc = _load_legacy(tmp_path / "test_city")
    assert doc is not None
    assert doc["network"]["pipes"][0]["max_capacity_mw"] == 380.0


def test_load_legacy_corrupt_returns_none(tmp_path):
    (tmp_path / "test_city").mkdir()
    (tmp_path / "test_city" / "test_city_legacy_meta.json").write_text(
        "{not json", encoding="utf-8"
    )
    assert _load_legacy(tmp_path / "test_city") is None


# ---------------------------------------------------------------------------
# build_scenario_from_composer integration — minimal composer dir
# ---------------------------------------------------------------------------


def _write_composer_dir(
    city_dir: Path,
    *,
    n_zones: int = 1,
    legacy_doc: dict[str, Any] | None = LEGACY_DOC,
) -> None:
    """Write a minimal composer output dir: npz + meta.json (+ legacy file)."""
    city_dir.mkdir()
    np.savez(
        city_dir / "test_city.npz",
        centroids=np.array([[108.95, 34.27], [108.96, 34.28]], dtype=np.float32)[
            :n_zones
        ],
        archetype_idx=np.array([[0, 2], [1, 3]], dtype=np.int8)[:n_zones],
        floor_area=np.array([120.0, 90.0], dtype=np.float32)[:n_zones],
        footprint_area=np.array([40.0, 30.0], dtype=np.float32)[:n_zones],
        is_heated=np.array([True, True], dtype=bool)[:n_zones],
        zone_id=np.arange(n_zones, dtype=np.int32),
    )
    (city_dir / "test_city_meta.json").write_text(
        json.dumps({"city": "test_city", "climate_zone": "2"}), encoding="utf-8"
    )
    if legacy_doc is not None:
        (city_dir / "test_city_legacy_meta.json").write_text(
            json.dumps(legacy_doc), encoding="utf-8"
        )


def test_build_scenario_applies_legacy_assets(tmp_path: Path) -> None:
    """Single-zone build: legacy existing_sources / network / substations land."""
    _write_composer_dir(tmp_path / "test_city")
    scenario = build_scenario_from_composer(
        "test_city", city_dir=tmp_path / "test_city",
    )

    assert scenario.legacy_network is not None
    # single-zone: per-composer-zone 剩余容量聚合为 Σ（C17 按 zone_ids 枚举
    # 消费——不聚合则只取 composer zone 0，其余 12 区容量被静默丢弃）
    assert scenario.legacy_network.per_zone_remaining_capacity_mw == [277.9]
    assert scenario.legacy_network.pipes[0].max_capacity_mw == 380.0
    # single-zone: legacy integer key "0" remapped to the city-name zone id
    assert scenario.spatial.zones[0].existing_sources == {
        "coal_chp": 320.5,
        "gas_boiler": 150.0,
    }
    assert [s.id for s in scenario.substations] == ["sub_0_1"]
    # C18 聚合按 zone_id 匹配——单 zone 必须重映射到城市名 zone id
    assert scenario.substations[0].zone_id == "test_city"
    assert scenario.substations[0].capacity_MW == 18.2


def test_build_scenario_without_legacy_unchanged(tmp_path: Path) -> None:
    """No legacy file → zero behaviour change (fields keep defaults)."""
    _write_composer_dir(tmp_path / "test_city", legacy_doc=None)
    scenario = build_scenario_from_composer(
        "test_city", city_dir=tmp_path / "test_city",
    )

    assert scenario.legacy_network is None
    assert scenario.substations == []
    assert scenario.spatial.zones[0].existing_sources == {}


def test_build_scenario_multi_zone_maps_legacy_per_zone(tmp_path: Path) -> None:
    """Multi-zone build: legacy integer ids map via ``str(zid)`` per zone."""
    doc = copy.deepcopy(LEGACY_DOC)
    doc["existing_sources"] = {
        "0": {"coal_chp": 320.5},
        "1": {"gas_boiler": 150.0},
    }
    doc["substations"] = [
        {"id": "sub_0_1", "zoneId": 0, "capacityMW": 18.2,
         "isExisting": True, "replacementValueCNY": 3600000},
        {"id": "sub_1_1", "zoneId": 1, "capacityMW": 12.4,
         "isExisting": False, "replacementValueCNY": 0},
    ]
    _write_composer_dir(tmp_path / "test_city", n_zones=2, legacy_doc=doc)
    scenario = build_scenario_from_composer(
        "test_city", builder=MultiZoneBuilder, city_dir=tmp_path / "test_city",
    )

    assert [z.id for z in scenario.spatial.zones] == ["0", "1"]
    assert scenario.spatial.zones[0].existing_sources == {"coal_chp": 320.5}
    assert scenario.spatial.zones[1].existing_sources == {"gas_boiler": 150.0}
    assert [s.zone_id for s in scenario.substations] == ["0", "1"]
    assert scenario.legacy_network is not None
    assert scenario.legacy_network.per_zone_remaining_capacity_mw == [182.3, 95.6]
