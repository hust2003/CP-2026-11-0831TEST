"""demography 指标查询的口径（db_id）优先级测试。

同键指标跨库并存（01 城市统计全市口径 / 04 城乡建设城区口径）时，
composer 按 COMPOSER-FIELDS-TO-USE.md 采信 01；01 无数据时回退任意库。
"""

import sqlite3

import pytest

from composer.demography import (
    _IndicatorSpec,
    _query_indicator_value_with_year,
    _resolve_with_fallback,
)


def _make_cursor(rows: list[tuple]) -> sqlite3.Cursor:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE v_values (
            db_id TEXT,
            indicator_id INTEGER,
            indicator TEXT,
            unit TEXT,
            priority TEXT,
            region TEXT,
            year INTEGER,
            value REAL,
            region_level TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO v_values VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    return conn.cursor()


_ROWS_01_04 = [
    # (db_id, indicator_id, indicator, unit, priority, region, year, value, region_level)
    ("01", 1, "城市人口密度", "人/平方公里", "P1", "西安", 2002, 1000.0, "市"),
    ("04", 1, "城市人口密度", "人/平方公里", "P1", "西安", 2004, 500.0, "市"),
]

_SPEC_DENSITY = _IndicatorSpec(
    "population_density_per_km2",
    ["城市人口密度"],
    unit_mul=1.0,
    is_int=False,
)


def test_01_preferred_over_04_despite_newer_year():
    """01 库（全市口径）优先——即使 04 库（城区口径）年份更新。"""
    cursor = _make_cursor(_ROWS_01_04)
    val, yr = _resolve_with_fallback(cursor, _SPEC_DENSITY, "西安", "陕西")
    assert val == 1000.0
    assert yr == 2002


def test_04_fallback_when_01_absent():
    """01 无数据时回退 04（保留跨库兜底能力）。"""
    rows = [r for r in _ROWS_01_04 if r[0] != "01"]
    cursor = _make_cursor(rows)
    val, yr = _resolve_with_fallback(cursor, _SPEC_DENSITY, "西安", "陕西")
    assert val == 500.0
    assert yr == 2004


def test_no_match_returns_none():
    cursor = _make_cursor([])
    val, yr = _resolve_with_fallback(cursor, _SPEC_DENSITY, "西安", "陕西")
    assert val is None
    assert yr is None


def test_query_with_db_id_filters():
    """_query_indicator_value_with_year 带 db_id 时只查该库。"""
    cursor = _make_cursor(_ROWS_01_04)
    val01, yr01 = _query_indicator_value_with_year(
        cursor, "城市人口密度", "西安", db_id="01"
    )
    assert (val01, yr01) == (1000.0, 2002)
    val04, yr04 = _query_indicator_value_with_year(
        cursor, "城市人口密度", "西安", db_id="04"
    )
    assert (val04, yr04) == (500.0, 2004)
    val_none, yr_none = _query_indicator_value_with_year(
        cursor, "城市人口密度", "西安", db_id="02"
    )
    assert (val_none, yr_none) == (None, None)


def test_no_db_id_keeps_legacy_behaviour():
    """不带 db_id 时保持原 ORDER BY year DESC 行为（向后兼容）。"""
    cursor = _make_cursor(_ROWS_01_04)
    val, yr = _query_indicator_value_with_year(cursor, "城市人口密度", "西安")
    assert (val, yr) == (500.0, 2004)
