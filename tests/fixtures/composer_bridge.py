"""Shared fixtures for composer_bridge / assembler tests."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from contracts.sim_spec import BuildingSpec


def make_buildings(n: int = 3) -> list[BuildingSpec]:
    """合成 n 栋楼。"""
    types = ["residential", "commercial", "industrial", "public"]
    return [
        BuildingSpec(
            building_id=f"b{i}",
            building_type=types[i % len(types)],
            era="pre-1980",
            floor_area_m2=100.0 + i * 50,
            footprint_area_m2=30.0 + i * 10,
            height_m=3.0,
            U_wall_W_per_m2K=0.8,
            U_roof_W_per_m2K=0.5,
            SHGC=0.6,
            ACH=0.3,
            zone_id=str(i % 2),
        )
        for i in range(n)
    ]


def fake_reader(df: pd.DataFrame):
    """返回一个注入到 ``load_buildings_from_gpkg`` 的 fake reader。"""

    def _read(path, *, layer="buildings"):
        return df

    return _read


def make_buildings_df() -> pd.DataFrame:
    """规范列的 DataFrame。"""
    return pd.DataFrame(
        {
            "building_id": [1, 2, 3],
            "building_type": ["residential", "commercial", "industrial"],
            "era": ["pre-1980", "2001-2015", None],
            "floor_area_m2": [100.0, 200.0, 300.0],
            "footprint_area_m2": [30.0, 50.0, 80.0],
            "n_floors": [1, 2, 3],
            "U_wall_W_per_m2K": [0.8, 0.6, 0.5],
            "U_roof_W_per_m2K": [0.5, 0.4, 0.3],
            "SHGC": [0.6, 0.5, 0.4],
            "ACH": [0.3, 0.5, 1.0],
            "climate_zone": ["2", "3", "1"],
            "centroid_lon": [108.9, 108.95, 109.0],
            "centroid_lat": [34.2, 34.25, 34.3],
            "is_heated": [True, True, False],
            "zone_id": ["0", "1", "0"],
            "height_m": [3.0, 6.0, 9.0],
        }
    )


@pytest.fixture
def composed_dir(tmp_path: Path) -> Path:
    """构造一个临时 composed 目录（gpkg 占位）。"""
    city = "TestCity"
    city_dir = tmp_path / "city" / city
    city_dir.mkdir(parents=True)
    gpkg_path = city_dir / f"{city}.gpkg"
    gpkg_path.write_bytes(b"fake-gpkg")
    return tmp_path
