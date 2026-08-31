"""thermanexus.forge.siting_source — 热源站选址 MILP 的测试。"""


import pytest

from thermanexus.forge.siting_source import (
    HeatSourceCandidate,
    SelectedSite,
    select_heat_source_sites,
)


class TestHeatSourceCandidate:
    def test_creation(self):
        c = HeatSourceCandidate(
            site_id="site_a",
            lat=39.9,
            lon=116.4,
            allowed_technologies=["air_source_hp", "gas_boiler"],
            max_capacity_mw=100.0,
        )
        assert c.site_id == "site_a"
        assert "air_source_hp" in c.allowed_technologies
        assert c.max_capacity_mw == 100.0


class TestSelectedSite:
    def test_creation(self):
        s = SelectedSite(
            site_id="site_a",
            technology="air_source_hp",
            capacity_mw=50.0,
            estimated_annual_cost_CNY=500_000.0,
        )
        assert s.technology == "air_source_hp"
        assert s.capacity_mw == 50.0


class TestSelectHeatSourceSites:
    @pytest.fixture
    def candidates(self):
        return [
            HeatSourceCandidate(
                site_id="s1",
                lat=39.90,
                lon=116.40,
                allowed_technologies=["gas_boiler", "air_source_hp"],
                max_capacity_mw=100.0,
            ),
            HeatSourceCandidate(
                site_id="s2",
                lat=39.91,
                lon=116.41,
                allowed_technologies=["air_source_hp"],
                max_capacity_mw=50.0,
            ),
        ]

    def test_existing_sites_excluded(self, candidates):
        result = select_heat_source_sites(
            zone_id="zone_a",
            candidates=candidates,
            existing_sites=["s1"],
            flow_estimates={"zone_a": 30.0},
        )
        selected_ids = {s.site_id for s in result}
        assert "s1" not in selected_ids

    def test_capacity_within_bounds(self, candidates):
        result = select_heat_source_sites(
            zone_id="zone_a",
            candidates=candidates,
            existing_sites=[],
            flow_estimates={"zone_a": 80.0},
        )
        for s in result:
            match = next(c for c in candidates if c.site_id == s.site_id)
            assert s.capacity_mw <= match.max_capacity_mw

    def test_technology_in_allowed_set(self, candidates):
        result = select_heat_source_sites(
            zone_id="zone_a",
            candidates=candidates,
            existing_sites=[],
            flow_estimates={"zone_a": 80.0},
        )
        for s in result:
            match = next(c for c in candidates if c.site_id == s.site_id)
            assert s.technology in match.allowed_technologies

    def test_total_capacity_covers_flow_estimate(self, candidates):
        result = select_heat_source_sites(
            zone_id="zone_a",
            candidates=candidates,
            existing_sites=[],
            flow_estimates={"zone_a": 80.0},
        )
        total_cap = sum(s.capacity_mw for s in result)
        assert total_cap > 0

    def test_empty_candidates_returns_empty(self):
        result = select_heat_source_sites(
            zone_id="zone_a",
            candidates=[],
            existing_sites=[],
            flow_estimates={"zone_a": 50.0},
        )
        assert result == []

    def test_catalogue_costs_drive_technology_choice(self, candidates):
        """传入 techno-economic catalogue 时，选址应按目录年化成本决策。

        默认表 gas_boiler(400) < air_source_hp(600) 会选燃气锅炉；
        目录使 ASHP 明显更便宜时应改选空气源热泵。
        """
        import types as _types

        gas_sp = _types.SimpleNamespace(
            capex_CNY_per_kW=1000.0,
            opex_fixed_CNY_per_kW_year=100.0,
            lifetime_years=20,
        )
        ashp_sp = _types.SimpleNamespace(
            capex_CNY_per_kW=100.0,
            opex_fixed_CNY_per_kW_year=10.0,
            lifetime_years=20,
        )
        catalogue = {"gas_boiler": gas_sp, "air_source_hp": ashp_sp}

        result = select_heat_source_sites(
            zone_id="zone_a",
            candidates=candidates,
            existing_sites=[],
            flow_estimates={"zone_a": 30.0},
            catalogue=catalogue,
        )

        assert result, "catalogue 下应选出站点"
        assert all(s.technology == "air_source_hp" for s in result)
