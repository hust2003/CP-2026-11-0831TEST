"""Network topology endpoint tests.

Covers the two real shapes of data the route must handle:

* **Tier C (no coordinates):** ``xian-001`` has 29 pipes but no zone
  geometry anywhere (zones carry no centroid, the composed gpkg is empty).
  The route must still return the pipe topology with non-empty ``pipes`` and
  a ``heatSources`` list derived from the enabled technologies.
* **Explicit sites:** a synthetic scenario with populated
  ``heat_source_sites`` returns those sites verbatim.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient


@pytest.fixture
def temp_config_dir():
    """Isolated scenario dir + registry so we can write a synthetic scenario."""
    with tempfile.TemporaryDirectory() as tmpdir:
        registry = os.path.join(tmpdir, "scenarios.yaml")
        with open(registry, "w", encoding="utf-8") as f:
            f.write("scenarios: []\n")
        old_cfg = os.environ.get("THERMANEXUS_CONFIG_DIR")
        old_reg = os.environ.get("THERMANEXUS_REGISTRY_PATH")
        os.environ["THERMANEXUS_CONFIG_DIR"] = tmpdir
        os.environ["THERMANEXUS_REGISTRY_PATH"] = registry
        yield Path(tmpdir)
        if old_cfg is not None:
            os.environ["THERMANEXUS_CONFIG_DIR"] = old_cfg
        else:
            os.environ.pop("THERMANEXUS_CONFIG_DIR", None)
        if old_reg is not None:
            os.environ["THERMANEXUS_REGISTRY_PATH"] = old_reg
        else:
            os.environ.pop("THERMANEXUS_REGISTRY_PATH", None)


def _write_scenario(tmpdir: Path, scenario_id: str, body: dict) -> None:
    d = tmpdir / scenario_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "scenario.json").write_text(
        json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8"
    )


_SYNTHETIC = {
    "meta": {
        "id": "net-001",
        "name": "Net Test",
        "description": "",
        "base_preset": "",
        "created": "",
        "tags": [],
    },
    "spatial": {
        "zones": [
            {"id": "z0", "name": "Z0", "building_archetypes": [],
             "siting": {}, "existing_sources": {}},
            {"id": "z1", "name": "Z1", "building_archetypes": [],
             "siting": {}, "existing_sources": {}},
        ],
        "network": {
            "pipes": [
                {"from_zone": "z0", "to_zone": "z1",
                 "length_m": 1000.0, "diameter_mm": 300.0, "is_existing": False},
            ],
            "pump_max_head_m": 50.0,
            "pump_efficiency": 0.72,
        },
        "heat_source_sites": [
            {"id": "site_a", "name": "Site A", "technology": "gas_boiler",
             "max_capacity_mw": 50.0},
        ],
    },
    "temporal": {"heating_season": {"start": "11-15", "end": "03-01"},
                "time_resolution_h": 1, "n_typical_days": 12},
    "comfort": {"T_min": 18.0, "T_max": 22.0},
    "economic": {
        "discount_rate": 0.05,
        "fuel_prices": {"natural_gas_CNY_per_MWh": 200.0,
                        "biomass_CNY_per_MWh": 180.0,
                        "coal_CNY_per_MWh": 120.0},
        "electricity_price_CNY_per_MWh": 600.0,
        "grid_emission_factor_tCO2_per_MWh": 0.6,
        "electricity_price_profile": None,
        "carbon_price_CNY_per_tCO2": 0.0,
    },
    "network_params": {"supply_temp_C": 75.0, "return_temp_C": 45.0,
                       "ground_temp_C": 10.0,
                       "heat_loss_coefficient_W_per_mK_default": 0.6},
    "technologies": {
        "sources": {
            "gas_boiler": {"enabled": True, "is_existing": False, "overrides": {}},
            "coal_chp": {"enabled": False, "is_existing": False, "overrides": {}},
        },
        "storage": {
            "water_tank": {"enabled": True, "is_existing": False, "overrides": {}},
        },
    },
    "optimization": {"pareto": False, "pareto_points": 10, "solver_timeout_s": 600},
    "demand_source": "physics",
}


@pytest.mark.anyio
async def test_network_xian_001_topology_no_geometry():
    """xian-001: pipes present, no geometry anywhere → Tier C still returns pipes."""
    from orchestration.api.main import app

    scenario_path = (
        Path(__file__).resolve().parent.parent.parent
        / "data" / "derived" / "xian-001" / "scenario.json"
    )
    if not scenario_path.exists():
        pytest.skip("xian-001 scenario not generated — run composer first")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/network/xian-001")

    assert resp.status_code == 200
    data = resp.json()
    assert data["scenarioId"] == "xian-001"
    # 146 pipes in xian-001（GBA 54-zone 重 compose，2026-08-11），each with from/to.
    assert len(data["pipes"]) == 146
    assert data["pipes"][0]["from"] == "5"
    assert "to" in data["pipes"][0]
    assert data["pipes"][0]["lengthM"] > 0
    # heatSources derived from the 6 enabled technologies.
    assert len(data["heatSources"]) == 6
    assert {s["id"] for s in data["heatSources"]} == {
        "coal_chp", "gas_boiler", "air_source_hp",
        "solar_thermal", "biomass_boiler", "electric_boiler",
    }
    # No geometry anywhere → zones have empty polygons (Tier C).
    assert isinstance(data["zones"], list)
    assert all(z["polygon"] == [] for z in data["zones"])


@pytest.mark.anyio
async def test_network_explicit_sites_and_tech_derived(temp_config_dir):
    """Synthetic scenario: explicit heat_source_sites returned; storage derived."""
    _write_scenario(temp_config_dir, "net-001", _SYNTHETIC)
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/network/net-001")

    assert resp.status_code == 200
    data = resp.json()
    assert data["scenarioId"] == "net-001"
    assert len(data["pipes"]) == 1
    assert data["pipes"][0]["from"] == "z0"
    assert data["pipes"][0]["to"] == "z1"
    # Explicit site wins over technology-derived sources.
    assert data["heatSources"] == [
        {"id": "site_a", "lon": None, "lat": None, "capacityMw": 50.0, "type": "gas_boiler"}
    ]
    # One enabled storage technology.
    assert data["storage"] == [
        {"id": "water_tank", "lon": None, "lat": None, "capacityMwh": 0.0}
    ]
    # Two zones, no geometry.
    assert [z["id"] for z in data["zones"]] == ["z0", "z1"]


@pytest.mark.anyio
async def test_network_scenario_not_found():
    from orchestration.api.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/network/does-not-exist")
    assert resp.status_code == 404
