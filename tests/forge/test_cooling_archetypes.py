"""制冷能力原型集（cooling-capable archetype set）——方案 D。

``_partition_zones`` 双集聚合：``building_archetypes`` = 采暖建筑（供热
语义不变）；``cooling_building_archetypes`` = 全部 commercial/public/
industrial（无论采暖与否——溴化锂集中供冷服务对象）。

背景：供热网时代只聚合 ``is_heated`` 建筑 → LP 制冷需求按采暖子集生成，
低估 9.2×（wuhan 实测：采暖集 8.6M m² vs 制冷存量 78.8M m²）。
"""

from __future__ import annotations

from contracts.physical import BuildingRecord
from contracts.scenario import BuildingArchetypeRef
from thermanexus.forge import MultiZoneBuilder, SingleZoneBuilder

_META = {
    "city": "TestCity",
    "climate_zone": "3",  # 夏热冬冷——southern_* 映射路径
    "energy_prices": {"city": "TestCity"},
}


def _bld(
    building_id: int,
    building_type: str,
    *,
    is_heated: bool,
    zone_id: int = 0,
    area: float = 1000.0,
) -> BuildingRecord:
    return BuildingRecord(
        building_id=building_id,
        building_type=building_type,
        era=None,
        floor_area_m2=area,
        footprint_area_m2=area / 2,
        n_floors=3,
        centroid_lon=108.95,
        centroid_lat=34.27,
        is_heated=is_heated,
        zone_id=zone_id,
    )


def _by_type(refs: list[BuildingArchetypeRef]) -> dict[str, float]:
    return {r.type: r.total_floor_area_m2 for r in refs}


class TestMultiZonePartitionDualSets:
    def test_heated_and_cooling_sets_split(self) -> None:
        """混合建筑（采暖住宅 + 采暖商业 + 未采暖商业 + 未采暖工业）→
        building_archetypes 只含采暖（住宅+商业）；cooling_building_
        archetypes 含全部商业/工业（无论采暖）。"""
        buildings = [
            _bld(1, "residential", is_heated=True, zone_id=0, area=5000.0),
            _bld(2, "commercial", is_heated=True, zone_id=0, area=2000.0),
            _bld(3, "commercial", is_heated=False, zone_id=0, area=3000.0),
            _bld(4, "industrial", is_heated=False, zone_id=0, area=4000.0),
        ]
        zones = MultiZoneBuilder()._partition_zones(buildings, _META)
        assert len(zones) == 1
        zone = zones[0]
        # 供热集：只含采暖建筑（住宅 + 商业）
        assert _by_type(zone.building_archetypes) == {
            "southern_residential": 5000.0,
            "southern_commercial": 2000.0,
        }
        # 制冷集：全部商业/工业（含未采暖），与供热集同款映射
        assert _by_type(zone.cooling_building_archetypes) == {
            "southern_commercial": 5000.0,
            "industrial": 4000.0,
        }

    def test_cooling_only_zone(self) -> None:
        """未采暖 public 建筑所在 zone：供热集为空、制冷集非空。"""
        buildings = [_bld(5, "public", is_heated=False, zone_id=1, area=6000.0)]
        zones = MultiZoneBuilder()._partition_zones(buildings, _META)
        assert len(zones) == 1
        zone = zones[0]
        assert zone.building_archetypes == []
        assert _by_type(zone.cooling_building_archetypes) == {
            "southern_commercial": 6000.0,
        }

    def test_per_zone_buckets_both_sets(self) -> None:
        """多 zone：双集都按 zone_id 分桶聚合。"""
        buildings = [
            _bld(1, "residential", is_heated=True, zone_id=0, area=5000.0),
            _bld(2, "commercial", is_heated=False, zone_id=0, area=3000.0),
            _bld(3, "commercial", is_heated=True, zone_id=1, area=1000.0),
            _bld(4, "industrial", is_heated=False, zone_id=1, area=4000.0),
        ]
        zones = MultiZoneBuilder()._partition_zones(buildings, _META)
        by_id = {z.id: z for z in zones}
        assert set(by_id) == {"0", "1"}
        assert _by_type(by_id["0"].building_archetypes) == {
            "southern_residential": 5000.0,
        }
        assert _by_type(by_id["0"].cooling_building_archetypes) == {
            "southern_commercial": 3000.0,
        }
        assert _by_type(by_id["1"].building_archetypes) == {
            "southern_commercial": 1000.0,
        }
        assert _by_type(by_id["1"].cooling_building_archetypes) == {
            "southern_commercial": 1000.0,
            "industrial": 4000.0,
        }


class TestSingleZonePartitionDualSets:
    def test_heated_and_cooling_sets_split(self) -> None:
        """单区 MVP 同款双集聚合。"""
        buildings = [
            _bld(1, "residential", is_heated=True, area=5000.0),
            _bld(2, "commercial", is_heated=False, area=3000.0),
            _bld(3, "industrial", is_heated=False, area=4000.0),
        ]
        (zone,) = SingleZoneBuilder()._partition_zones(buildings, _META)
        assert _by_type(zone.building_archetypes) == {
            "southern_residential": 5000.0,
        }
        assert _by_type(zone.cooling_building_archetypes) == {
            "southern_commercial": 3000.0,
            "industrial": 4000.0,
        }

    def test_no_cooling_buildings_empty_set(self) -> None:
        """单区无制冷能力建筑（纯采暖住宅）→ cooling 集空列表。"""
        buildings = [_bld(1, "residential", is_heated=True, area=5000.0)]
        (zone,) = SingleZoneBuilder()._partition_zones(buildings, _META)
        assert zone.cooling_building_archetypes == []
        assert _by_type(zone.building_archetypes) == {
            "southern_residential": 5000.0,
        }

    def test_no_buildings_at_all(self) -> None:
        """无建筑 → 双集均空（与既有 heated-only 空行为一致）。"""
        (zone,) = SingleZoneBuilder()._partition_zones([], _META)
        assert zone.building_archetypes == []
        assert zone.cooling_building_archetypes == []
