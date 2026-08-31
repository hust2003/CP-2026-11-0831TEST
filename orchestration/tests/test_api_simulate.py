"""POST /simulate/init 和 POST /simulate/step 端点的测试。

覆盖 init、step 序列、错误情况，以及端到端流程。
包含新主路径（``city`` → composed + derived → SimSpec）的测试。
"""

from __future__ import annotations

import contextlib
import json

import pytest
from fastapi.testclient import TestClient

from contracts.mpc import Observation
from orchestration.api.main import app
from orchestration.backends.thermasim import reset_engine
from orchestration.backends.thermasim_paths import scenario_path
from tests.fixtures.composer_bridge import make_buildings_df
from thermasim.generation.pipeline import run_generation_pipeline

client = TestClient(app)


# ---------------------------------------------------------------------------
# Autouse fixture: reset engine state
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clear_sim_engine() -> None:
    """Reset the in-process engine slot before each test to ensure isolation."""
    reset_engine()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_weather(n_hours: int = 72) -> dict:
    """Create a minimal WeatherProfile dict with *n_hours* of hourly data."""
    return {
        "timesteps": list(range(n_hours)),
        "T_ambient": [5.0] * n_hours,
        "GHI": [200.0] * n_hours,
        "wind_speed": [2.0] * n_hours,
    }


def _make_command(timestep: int = 0) -> dict:
    """Create a minimal ControlCommand dict with all zeros."""
    return {
        "timestep": timestep,
        "source_setpoints": {},
        "storage_commands": {},
    }


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def weather_72h() -> dict:
    return _make_weather(72)


@pytest.fixture
def weather_24h() -> dict:
    return _make_weather(24)


# ---------------------------------------------------------------------------
# Tests: /simulate/init
# ---------------------------------------------------------------------------


class TestSimulateInit:
    """Tests for POST /simulate/init."""

    def test_init_returns_200_with_observation_fields(self, weather_72h: dict) -> None:
        """Init returns 200 and response contains node_temperatures and storage_soc."""
        payload = {
            "weather": weather_72h,
            "dt_min": 60,
            "random_seed": 42,
        }
        response = client.post("/simulate/init", json=payload)
        assert response.status_code == 200, response.text
        data = response.json()
        assert "nodeTemperatures" in data
        assert "storageSoc" in data
        assert "pipeFlows" in data
        assert "timestep" in data
        assert "noiseFlags" in data

    def test_init_observation_passes_model_validate(self, weather_72h: dict) -> None:
        """Init response passes Observation.model_validate()."""
        payload = {
            "weather": weather_72h,
            "dt_min": 60,
            "random_seed": 42,
        }
        response = client.post("/simulate/init", json=payload)
        assert response.status_code == 200
        obs = Observation.model_validate(response.json())
        assert isinstance(obs.timestep, int)
        assert isinstance(obs.node_temperatures, dict)
        assert isinstance(obs.storage_soc, dict)

    def test_init_with_scenario_id_loads_from_config(self, weather_72h: dict) -> None:
        """Init with scenario_id loads scenario from data/derived/{id}/scenario.json."""
        payload = {
            "weather": weather_72h,
            "dt_min": 60,
            "scenario_id": "xian-001",
            "random_seed": 42,
        }
        response = client.post("/simulate/init", json=payload)
        assert response.status_code == 200, response.text
        data = response.json()
        assert "nodeTemperatures" in data

    def test_init_with_nonexistent_scenario_id_returns_404(
        self, weather_72h: dict
    ) -> None:
        """Init with a non-existent scenario_id returns 404."""
        payload = {
            "weather": weather_72h,
            "dt_min": 60,
            "scenario_id": "nonexistent-999",
            "random_seed": 42,
        }
        response = client.post("/simulate/init", json=payload)
        assert response.status_code == 404
        assert "detail" in response.json()


# ---------------------------------------------------------------------------
# Tests: /simulate/step
# ---------------------------------------------------------------------------


class TestSimulateStep:
    """Tests for POST /simulate/step."""

    def test_step_without_init_returns_400(self) -> None:
        """Calling /simulate/step without prior init returns 400."""
        command = _make_command(timestep=0)
        response = client.post("/simulate/step", json=command)
        assert response.status_code == 400
        data = response.json()
        assert "detail" in data
        assert "Not initialized" in data["detail"]

    def test_init_then_step_three_times_returns_200(
        self, weather_72h: dict
    ) -> None:
        """After init, three consecutive step calls each return 200."""
        # Init
        init_payload = {
            "weather": weather_72h,
            "dt_min": 60,
            "random_seed": 42,
        }
        init_resp = client.post("/simulate/init", json=init_payload)
        assert init_resp.status_code == 200

        # Step x 3
        for i in range(3):
            command = _make_command(timestep=i)
            resp = client.post("/simulate/step", json=command)
            assert resp.status_code == 200, f"step {i} failed: {resp.text}"
            data = resp.json()
            assert "nodeTemperatures" in data
            assert "storageSoc" in data
            assert "pipeFlows" in data

    def test_step_observation_passes_model_validate(
        self, weather_72h: dict
    ) -> None:
        """Step response passes Observation.model_validate()."""
        # Init
        init_payload = {
            "weather": weather_72h,
            "dt_min": 60,
            "random_seed": 42,
        }
        client.post("/simulate/init", json=init_payload)

        # Step
        command = _make_command(timestep=0)
        resp = client.post("/simulate/step", json=command)
        assert resp.status_code == 200
        obs = Observation.model_validate(resp.json())
        assert isinstance(obs.timestep, int)
        assert isinstance(obs.node_temperatures, dict)
        assert isinstance(obs.pipe_flows, dict)

    def test_step_returns_different_timesteps(self, weather_72h: dict) -> None:
        """Consecutive steps return incrementing timestep values."""
        init_payload = {
            "weather": weather_72h,
            "dt_min": 60,
            "random_seed": 42,
        }
        client.post("/simulate/init", json=init_payload)

        timesteps: list[int] = []
        for i in range(3):
            command = _make_command(timestep=i)
            resp = client.post("/simulate/step", json=command)
            assert resp.status_code == 200
            timesteps.append(resp.json()["timestep"])

        # Timesteps should be strictly increasing
        assert timesteps == sorted(timesteps), f"timesteps not monotonic: {timesteps}"
        assert len(set(timesteps)) == 3, f"timesteps not unique: {timesteps}"


# ---------------------------------------------------------------------------
# End-to-end test
# ---------------------------------------------------------------------------


class TestSimulateEndToEnd:
    """End-to-end test: init with 3-zone scenario, 72h weather, then step x 6."""

    @pytest.fixture(scope="class")
    @classmethod
    def three_zone_scenario_id(cls) -> str:
        """Generate a 3-zone scenario, write to data/composed/, return scenario_id.

        Uses the class-scoped fixture to generate the scenario only once.
        Cleans up the config file after all tests in the class.
        """
        params = {
            "city": {"name": "Beijing", "lat": 39.9, "lng": 116.4},
            "zones": [
                {
                    "id": "zone_a",
                    "name": "Zone A",
                    "building_mix": {"residential_heavy": 0.5, "commercial": 0.5},
                },
                {
                    "id": "zone_b",
                    "name": "Zone B",
                    "building_mix": {"residential_light": 0.6, "commercial": 0.4},
                },
                {
                    "id": "zone_c",
                    "name": "Zone C",
                    "building_mix": {"industrial": 0.7, "commercial": 0.3},
                },
            ],
            "temporal": {
                "heating_season": {"start": "11-01", "end": "11-03"},
                "time_resolution_h": 1,
            },
            "economic": {
                "fuel_prices": {
                    "natural_gas_CNY_per_MWh": 300.0,
                    "biomass_CNY_per_MWh": 200.0,
                    "coal_CNY_per_MWh": 120.0,
                },
                "electricity_price_CNY_per_MWh": 650.0,
                "carbon_price_CNY_per_tCO2": 50.0,
            },
            "tech_mix": {
                "source_types": ["gas_boiler", "air_source_hp"],
                "storage_types": ["water_tank"],
            },
            "network_pipe_density": 1.0,
            "random_seed": 99,
        }
        result = run_generation_pipeline(params)
        scenario = result["scenario"]

        # Write scenario to data/derived/{id}/scenario.json with a unique test id
        scenario_id = "test-e2e-3zone-temp"
        scenario_dir = scenario_path(scenario_id).parent
        scenario_dir.mkdir(parents=True, exist_ok=True)
        scenario_file = scenario_dir / "scenario.json"

        # Serialize ScenarioModel to JSON
        scenario_json = scenario.model_dump(mode="json")
        scenario_file.write_text(json.dumps(scenario_json, ensure_ascii=False), encoding="utf-8")

        yield scenario_id

        # Cleanup
        if scenario_file.exists():
            scenario_file.unlink()
        # Remove empty dir
        with contextlib.suppress(OSError):
            scenario_dir.rmdir()

    def test_e2e_init_3zone_72h_weather_step_6(
        self, three_zone_scenario_id: str
    ) -> None:
        """End-to-end: init(3-zone, 72h weather) -> step x 6 -> all validate."""
        weather = _make_weather(72)

        # Init with 3-zone scenario
        init_payload = {
            "weather": weather,
            "dt_min": 5,
            "scenario_id": three_zone_scenario_id,
            "random_seed": 99,
        }
        init_resp = client.post("/simulate/init", json=init_payload)
        assert init_resp.status_code == 200, f"init failed: {init_resp.text}"
        init_obs = Observation.model_validate(init_resp.json())
        assert init_obs is not None

        # Step x 6 (30 min total with dt_min=5)
        observations: list[Observation] = []
        for i in range(6):
            command = {
                "timestep": i,
                "source_setpoints": {},
                "storage_commands": {},
            }
            resp = client.post("/simulate/step", json=command)
            assert resp.status_code == 200, f"step {i} failed: {resp.text}"
            obs = Observation.model_validate(resp.json())
            observations.append(obs)

        # All 6 observations are valid
        assert len(observations) == 6
        for obs in observations:
            assert isinstance(obs.node_temperatures, dict)
            assert isinstance(obs.storage_soc, dict)
            assert isinstance(obs.pipe_flows, dict)
            assert obs.noise_flags is not None

        # Timesteps are strictly increasing
        ts = [o.timestep for o in observations]
        assert ts == sorted(ts), f"timesteps not monotonic: {ts}"
        assert len(set(ts)) == 6, f"timesteps not unique: {ts}"


# ---------------------------------------------------------------------------
# 新主路径测试：city → composed + derived → SimSpec
# ---------------------------------------------------------------------------


class TestSimulateInitCityPath:
    """Tests for POST /simulate/init with ``city`` (composed + derived path)."""

    @pytest.fixture(autouse=True)
    def _setup_composed(self, tmp_path, monkeypatch) -> None:
        """构造临时 composed 目录并注入 fake gpkg reader。"""
        city = "TestCity"
        city_dir = tmp_path / "city" / city
        city_dir.mkdir(parents=True)
        gpkg_path = city_dir / f"{city}.gpkg"
        gpkg_path.write_bytes(b"fake-gpkg")

        import thermasim.data.composer_bridge as bridge

        monkeypatch.setattr(
            bridge, "_read_layer_default",
            lambda path, *, layer: make_buildings_df(),
        )

        # 让 build_engine 使用的 assemble_sim_spec（orchestration.backends.
        # thermasim 模块顶部绑定引用）以 tmp_path 作为 composed_root
        import orchestration.backends.thermasim as backend_module
        import thermasim.data.sim_spec_assembler as assembler

        self._assemble = assembler.assemble_sim_spec
        monkeypatch.setattr(
            backend_module,
            "assemble_sim_spec",
            lambda city, scenario_id=None, **kw: self._assemble(
                city, scenario_id, composed_root=tmp_path,
                **{k: v for k, v in kw.items() if k != "composed_root"},
            ),
        )
        self._tmp_path = tmp_path

    def test_init_city_returns_observation(self) -> None:
        """``city`` 路径返回合法 Observation。"""
        payload = {
            "weather": _make_weather(24),
            "dt_min": 60,
            "city": "TestCity",
            "random_seed": 42,
        }
        response = client.post("/simulate/init", json=payload)
        assert response.status_code == 200, response.text
        obs = Observation.model_validate(response.json())
        assert isinstance(obs.node_temperatures, dict)
        assert isinstance(obs.storage_soc, dict)

    def test_init_city_missing_gpkg_returns_404(self) -> None:
        """``city`` 不存在时返回 404。"""
        payload = {
            "weather": _make_weather(24),
            "dt_min": 60,
            "city": "NonExistentCity",
        }
        response = client.post("/simulate/init", json=payload)
        assert response.status_code == 404

    def test_init_city_then_step(self) -> None:
        """``city`` init 后 step 正常。"""
        payload = {
            "weather": _make_weather(24),
            "dt_min": 60,
            "city": "TestCity",
            "random_seed": 42,
        }
        init_resp = client.post("/simulate/init", json=payload)
        assert init_resp.status_code == 200

        command = _make_command(timestep=0)
        step_resp = client.post("/simulate/step", json=command)
        assert step_resp.status_code == 200, step_resp.text
        obs = Observation.model_validate(step_resp.json())
        assert isinstance(obs.node_temperatures, dict)
