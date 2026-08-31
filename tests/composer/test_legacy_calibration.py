"""Task 3 — CNKI legacy 指标查询。"""

import sqlite3

from composer.demography import query_heating_indicators


def test_query_heating_indicators_xian():
    """西安 2024 真实值（CNKI 库实测）。"""
    got = query_heating_indicators("西安")
    assert got["primary_km"] == 2271.0        # #36 一级管网
    assert got["secondary_km"] == 990.0       # #37 二级管网
    assert got["capacity_mw"] == 22264.0      # #18 热水供热能力
    assert got["chp_mw"] == 4310.0            # #21 热电厂
    assert got["boiler_mw"] == 15045.0        # #33 锅炉房


def test_query_heating_indicators_unknown_city():
    got = query_heating_indicators("不存在的城市")
    assert got["primary_km"] is None
    assert got["capacity_mw"] is None


def test_query_heating_indicators_prefers_city_level(tmp_path):
    """'吉林' 类歧义输入：LIKE 同时命中省/市行时只取市级行（level='市'）。"""
    db = tmp_path / "fake.db"
    con = sqlite3.connect(db)
    con.executescript(
        """
        CREATE TABLE regions (id INTEGER PRIMARY KEY, name TEXT, level TEXT);
        CREATE TABLE obs_values (
            indicator_id INTEGER, region_id INTEGER, year INTEGER, value REAL
        );
        INSERT INTO regions (id, name, level) VALUES (1, '吉林省', '省');
        INSERT INTO regions (id, name, level) VALUES (2, '吉林市', '市');
        INSERT INTO obs_values (indicator_id, region_id, year, value)
            VALUES (36, 1, 2024, 8984.0);
        INSERT INTO obs_values (indicator_id, region_id, year, value)
            VALUES (36, 2, 2024, 1092.0);
        """
    )
    con.commit()
    con.close()
    got = query_heating_indicators("吉林", db_path=str(db))
    assert got["primary_km"] == 1092.0  # 吉林市 #36 2024（省行为 8984.0）


def test_query_heating_indicators_skips_null_latest_year(tmp_path):
    """最新年份值为 NULL 时回退到上一非空年份。"""
    db = tmp_path / "fake.db"
    con = sqlite3.connect(db)
    con.executescript(
        """
        CREATE TABLE regions (id INTEGER PRIMARY KEY, name TEXT, level TEXT);
        CREATE TABLE obs_values (
            indicator_id INTEGER, region_id INTEGER, year INTEGER, value REAL
        );
        INSERT INTO regions (id, name, level) VALUES (1, '测试市', '市');
        INSERT INTO obs_values (indicator_id, region_id, year, value)
            VALUES (36, 1, 2024, NULL);
        INSERT INTO obs_values (indicator_id, region_id, year, value)
            VALUES (36, 1, 2023, 100.0);
        INSERT INTO obs_values (indicator_id, region_id, year, value)
            VALUES (18, 1, 2024, 500.0);
        """
    )
    con.commit()
    con.close()
    got = query_heating_indicators("测试市", db_path=str(db))
    assert got["primary_km"] == 100.0   # 2024 NULL → 回退 2023
    assert got["capacity_mw"] == 500.0  # 2024 非空直接取
