"""Task 5/6 — legacy 生成算法核心 + 输出写入。"""

import json

import numpy as np
import pytest

from composer.legacy_generator import (
    CalibrationInput,
    LegacyGenerated,
    LegacyParams,
    _build_primary_network,
    _build_secondary_pipes,
    _pipe_capacity_mw,
    _place_substations,
    _required_diameter_mm,
    build_calibration,
    generate_legacy,
    write_legacy_gpkg,
    write_legacy_meta,
)


@pytest.fixture
def fake_meta() -> dict:
    return {
        "city": "西安",
        "random_seed": 123,
        "n_zones": 2,
        "climate_zone": "2",
        "demographics": {"heating_area_10k_m2": 44023.5},
    }


@pytest.fixture
def fake_arrays() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(0)
    n = 200
    zones = rng.integers(0, 2, size=n)
    return {
        "centroids": rng.uniform(108.8, 109.1, size=(n, 2)).astype(np.float32),
        "floor_area": rng.uniform(100, 3000, size=n).astype(np.float32),
        "is_heated": rng.random(n) < 0.8,
        "zone_id": zones.astype(np.int32),
    }


def test_build_calibration_l1_cnki(monkeypatch, tmp_path):
    """L1：CNKI 指标进入标定输入。"""
    monkeypatch.setattr(
        "composer.demography.query_heating_indicators",
        lambda city, db_path=None: {
            "primary_km": 2271.0, "secondary_km": 990.0,
            "capacity_mw": 22264.0, "chp_mw": 4310.0, "boiler_mw": 15045.0,
        },
    )
    cal = build_calibration("西安", cnki_db="(monkeypatched)")
    assert cal.source == "cnki"
    assert cal.primary_km == 2271.0
    assert cal.capacity_mw == 22264.0


def test_build_calibration_l2_virtual_no_cnki(monkeypatch):
    """L2：无 CNKI → 容量/长度 None（规模自洽由生成器推导）。"""
    monkeypatch.setattr(
        "composer.demography.query_heating_indicators",
        lambda city, db_path=None: {
            "primary_km": None, "secondary_km": None,
            "capacity_mw": None, "chp_mw": None, "boiler_mw": None,
        },
    )
    cal = build_calibration("virtual-small-001")
    assert cal.source == "virtual"
    assert cal.capacity_mw is None


def test_generate_legacy_basic(fake_arrays, fake_meta):
    """生成器产出结构完整、规模自洽。"""
    out = generate_legacy(
        "西安", fake_arrays, fake_meta,
        seed=123,
        params=LegacyParams(),
        calibration=CalibrationInput(source="virtual", assumptions=[]),
    )
    assert isinstance(out, LegacyGenerated)
    assert len(out.pipes) == 2          # K=2 → 双线平行成环（spec §拓扑）
    assert all(p["diameter_mm"] > 0 for p in out.pipes)
    assert len(out.remaining_capacity) == 2  # 逐 zone
    # spec §7：剩余容量 = 裕度 × 现状负荷（与管径能力解耦）
    params = LegacyParams()
    heated = fake_arrays["is_heated"]
    for z in range(2):
        load = float(
            fake_arrays["floor_area"][heated & (fake_arrays["zone_id"] == z)].sum()
        ) * 55.0 / 1e6
        assert out.remaining_capacity[z] == round(
            max(0.0, load * params.capacity_margin), 1
        )
    assert all(r > 0 for r in out.remaining_capacity)  # 裕度保证剩余 > 0
    assert out.is_looped is True        # K=2 → 双线成环（spec §拓扑）


def test_legacy_params_from_yaml():
    """LegacyParams.from_yaml 读取真实 legacy.yaml 假设参数。"""
    params = LegacyParams.from_yaml()
    assert params.capacity_margin == 0.35
    assert params.flow_velocity_m_per_s == 2.0
    assert params.supply_delta_t_c == 25.0
    assert params.supply_temp_c == 95.0
    assert params.station_capacity_range_mw == (5.0, 20.0)
    assert params.station_replacement_cny_per_mw == 200000.0
    assert params.secondary_branch_max_buildings == 20


def test_build_primary_network_looped_for_three_plus_zones():
    """n_zones>=3 → 边数 >= n 且全部 zone 入网（凸包补边闭合出环）。"""
    rng = np.random.default_rng(7)
    n = 5
    edges = _build_primary_network(rng.uniform(0, 5000, n), rng.uniform(0, 5000, n), n)
    nodes = {a for a, b, _ in edges} | {b for a, b, _ in edges}
    assert nodes == set(range(n))       # 连通：所有 zone 入网
    assert len(edges) >= n              # 树仅 n-1 条边 → 多出边构成环
    assert all(a != b for a, b, _ in edges)


def test_build_primary_network_k2_double_line_loop():
    """K=2 → 双线平行连接成环（spec §拓扑：单线 + is_looped=False 是缺陷）。"""
    edges = _build_primary_network(np.array([0.0, 10.0]), np.array([0.0, 0.0]), 2)
    assert len(edges) == 2
    (a0, b0, d0), (a1, b1, d1) = edges
    assert {a0, b0} == {a1, b1} == {0, 1}
    assert (a0, b0) != (a1, b1)         # 双线互为反向（并行双回路）
    assert d0 == pytest.approx(10.0)
    assert d1 == pytest.approx(10.0)


def test_generate_legacy_l3_default_coverage(fake_arrays):
    """L3 兜底（spec §L3）：供热面积缺失 → is_heated 按默认覆盖率重采样。

    无任何供热面积信息时，生成器按 defaults.yaml 默认覆盖率（0.6）× 总
    建筑面积推算——重采样接网 mask 使覆盖率 = 目标值，种子决定确定性。
    """
    meta = {
        "city": "虚拟城", "random_seed": 1, "n_zones": 2, "climate_zone": "2",
        "demographics": {},
    }
    kw = {
        "params": LegacyParams(),
        "calibration": CalibrationInput(source="virtual", assumptions=[]),
        "default_coverage": 0.6,
    }
    out = generate_legacy("虚拟城", fake_arrays, meta, seed=1, **kw)
    assert out.coverage_check == pytest.approx(0.6)
    assert any("默认覆盖率" in a for a in out.calibration.assumptions)
    # 同种子确定性：重采样不改变其余生成结果
    out2 = generate_legacy("虚拟城", fake_arrays, meta, seed=1, **kw)
    assert out.pipes == out2.pipes
    assert out.remaining_capacity == out2.remaining_capacity
    assert out.substations == out2.substations


def test_generate_legacy_l1_keeps_reported_coverage(fake_arrays, fake_meta):
    """L1/L2：供热面积存在 → 覆盖率校验口径，不做重采样（L3 专属）。"""
    out = generate_legacy(
        "西安", fake_arrays, fake_meta, seed=123,
        params=LegacyParams(),
        calibration=CalibrationInput(source="virtual", assumptions=[]),
        default_coverage=0.6,
    )
    assert out.coverage_check == pytest.approx(
        min(1.0, 44023.5 * 1e4 / float(fake_arrays["floor_area"].sum()))
    )
    assert not any("默认覆盖率" in a for a in out.calibration.assumptions)


def test_generate_legacy_seed_determinism(fake_arrays, fake_meta):
    """同种子两次生成 → 输出完全一致（KMeans 换热站落位确定性）。"""
    kw = {
        "params": LegacyParams(),
        "calibration": CalibrationInput(source="virtual", assumptions=[]),
    }
    a = generate_legacy("西安", fake_arrays, fake_meta, seed=42, **kw)
    b = generate_legacy("西安", fake_arrays, fake_meta, seed=42, **kw)
    assert a.pipes == b.pipes
    assert a.secondary_pipes == b.secondary_pipes
    assert a.substations == b.substations
    assert a.existing_sources == b.existing_sources
    assert a.remaining_capacity == b.remaining_capacity
    assert [s["centroid_lon"] for s in a.substations] == [
        s["centroid_lon"] for s in b.substations
    ]


def test_required_diameter_mm_overflow_clamp():
    """超大负荷 → 标准管径序列封顶 1000mm。"""
    assert _required_diameter_mm(1e6, LegacyParams()) == 1000.0


def test_pipe_capacity_mw_hand_calc():
    """DN500 @ ΔT=25°C、v=2.0 m/s → c·ρ·ΔT·v·A ≈ 39.86 MW。"""
    cap = _pipe_capacity_mw(500.0, LegacyParams())
    assert cap == pytest.approx(39.86, abs=0.01)


def test_generate_legacy_l1_existing_sources_total(fake_arrays, fake_meta):
    """L1：capacity_mw 给定 → existing_sources 总量 ≈ capacity_mw。"""
    cal = CalibrationInput(source="cnki", capacity_mw=1000.0, chp_mw=550.0, boiler_mw=450.0)
    out = generate_legacy(
        "西安", fake_arrays, fake_meta, seed=123,
        params=LegacyParams(), calibration=cal,
    )
    total = sum(v for src in out.existing_sources.values() for v in src.values())
    assert total == pytest.approx(1000.0, abs=0.5)


def test_place_substations_skips_empty_zone():
    """无接网建筑的 zone → 不产生换热站。"""
    rng = np.random.default_rng(3)
    centroids = rng.uniform(108.9, 109.0, size=(10, 2))
    zone_id = np.zeros(10, dtype=np.int32)
    zone_load = np.array([10.0, 5.0])
    stations = _place_substations(centroids, zone_id, zone_load, 2, LegacyParams())
    assert stations
    assert all(s["zoneId"] == 0 for s in stations)


def test_generate_legacy_single_zone_degenerate():
    """单 zone：一级网为空（0 容量）、剩余 = 裕度 × 负荷、非环状。"""
    rng = np.random.default_rng(4)
    n = 100
    arrays = {
        "centroids": rng.uniform(108.9, 109.0, size=(n, 2)).astype(np.float32),
        "floor_area": rng.uniform(100, 3000, size=n).astype(np.float32),
        "is_heated": np.ones(n, dtype=bool),
        "zone_id": np.zeros(n, dtype=np.int32),
    }
    meta = {"n_zones": 1, "random_seed": 1}
    out = generate_legacy(
        "单zone", arrays, meta, seed=1,
        params=LegacyParams(), calibration=CalibrationInput(source="virtual"),
    )
    assert out.pipes == []
    # 单 zone 无一级网，但剩余 = 裕度 × 现状负荷（spec 公式，与管径解耦）
    load0 = float(arrays["floor_area"].sum()) * 55.0 / 1e6
    assert out.remaining_capacity == [round(max(0.0, load0 * 0.35), 1)]
    assert out.is_looped is False


def test_secondary_pipes_no_duplication_per_station():
    """n_st>1 时二级网只链本站簇内建筑——无跨站重复。"""
    rng = np.random.default_rng(1)
    n = 400
    centroids = rng.uniform(108.9, 109.0, size=(n, 2)).astype(np.float32)
    zone_id = np.zeros(n, dtype=np.int32)
    zone_load = np.array([120.0])
    params = LegacyParams(
        station_capacity_range_mw=(5.0, 20.0), secondary_branch_max_buildings=1000,
    )
    stations = _place_substations(centroids, zone_id, zone_load, 1, params, random_state=0)
    assert len(stations) >= 2
    members = sum(len(s["cluster_idx"]) for s in stations)
    assert members == n                     # 站簇覆盖全部接网建筑（无遗漏）
    pipes = _build_secondary_pipes(centroids, zone_id, stations, params)
    assert len(pipes) == n - len(stations)  # 每簇链式 size-1 条（无跨站重复）


def test_write_legacy_meta_and_gpkg(tmp_path, fake_arrays, fake_meta):
    """Task 6 — legacy_meta.json + legacy_network.gpkg 落盘，schema 与图层齐备。"""
    out = generate_legacy(
        "西安", fake_arrays, fake_meta, seed=123,
        params=LegacyParams(),
        calibration=CalibrationInput(source="virtual", assumptions=["测试假设"]),
    )
    meta_path = write_legacy_meta(tmp_path, out)
    gpkg_path = write_legacy_gpkg(tmp_path, out)
    assert meta_path.exists() and meta_path.stat().st_size > 0
    assert gpkg_path.exists() and gpkg_path.stat().st_size > 0
    doc = json.loads(meta_path.read_text(encoding="utf-8"))
    assert doc["network"]["pipes"][0]["max_capacity_mw"] > 0
    assert doc["existing_sources"]["0"]  # 整数 zone key 序列化为字符串
    assert doc["coverage_pct"] == 100.0  # 供热面积远大于全量建筑面积 → 封顶 100%
    assert doc["calibration"]["assumptions"] == [
        "测试假设",
        "容量裕度 0.35",
        "热指标 55 W/m²",
        "供回水温差 25 °C",
        "设计流速 2.0 m/s",
        "换热站单站容量区间 5-20 MW",
        "覆盖率校验：供热面积/总建筑面积 = 100.0%（近似口径）",
    ]
    assert doc["network"]["supply_temp_c"] == 95.0
    import geopandas as gpd
    layers = gpd.list_layers(gpkg_path)["name"].tolist()
    assert "existing_primary_pipes" in layers
    assert "substations" in layers


def test_write_legacy_gpkg_single_zone(tmp_path):
    """单 zone（一级网为空）→ 写入不抛异常，4 图层齐全（一级网图层为空）。"""
    rng = np.random.default_rng(4)
    n = 100
    arrays = {
        "centroids": rng.uniform(108.9, 109.0, size=(n, 2)).astype(np.float32),
        "floor_area": rng.uniform(100, 3000, size=n).astype(np.float32),
        "is_heated": np.ones(n, dtype=bool),
        "zone_id": np.zeros(n, dtype=np.int32),
    }
    meta = {"n_zones": 1, "random_seed": 1}
    out = generate_legacy(
        "单zone", arrays, meta, seed=1,
        params=LegacyParams(), calibration=CalibrationInput(source="virtual"),
    )
    assert out.pipes == []  # 单 zone 无一级网
    gpkg_path = write_legacy_gpkg(tmp_path, out)  # 不得抛异常
    import geopandas as gpd
    layers = gpd.list_layers(gpkg_path)["name"].tolist()
    assert set(layers) == {
        "existing_primary_pipes", "existing_secondary_pipes",
        "existing_sources", "substations",
    }
    assert len(gpd.read_file(gpkg_path, layer="existing_primary_pipes")) == 0


def test_write_legacy_meta_coverage_pct_none(tmp_path, fake_arrays):
    """无 demographics.heating_area_10k_m2 → coverage_pct 为 null，不追加覆盖率假设。

    参数留痕无条件追加；输入对象未被改写（非变异 replace）。
    """
    meta = {"city": "西安", "n_zones": 2, "random_seed": 123}
    cal_in = CalibrationInput(source="virtual", assumptions=["测试假设"])
    out = generate_legacy(
        "西安", fake_arrays, meta, seed=123,
        params=LegacyParams(),
        calibration=cal_in,
    )
    assert out.coverage_check is None
    assert cal_in.assumptions == ["测试假设"]  # 输入对象未被改写
    assert out.calibration.assumptions == [
        "测试假设",
        "容量裕度 0.35",
        "热指标 55 W/m²",
        "供回水温差 25 °C",
        "设计流速 2.0 m/s",
        "换热站单站容量区间 5-20 MW",
    ]
    meta_path = write_legacy_meta(tmp_path, out)
    doc = json.loads(meta_path.read_text(encoding="utf-8"))
    assert doc["coverage_pct"] is None
    assert doc["calibration"]["assumptions"] == out.calibration.assumptions


def test_l1_length_calibration_note(fake_arrays, fake_meta):
    """L1（CNKI 标定）下生成长度 vs #36/#37 差异 >30% → 留痕不强制缩放。

    fake 数据生成长度仅数 km 量级，与 CNKI 全市域口径（2271/990 km）
    必然差异 >>30%——留痕字符串包含 'vs CNKI #36/#37'。
    """
    cal = CalibrationInput(
        source="cnki",
        primary_km=2271.0,
        secondary_km=990.0,
        capacity_mw=22264.0,
        chp_mw=4310.0,
        boiler_mw=15045.0,
    )
    out = generate_legacy(
        "西安", fake_arrays, fake_meta, seed=123,
        params=LegacyParams(), calibration=cal,
    )
    notes = [a for a in out.calibration.assumptions if "vs CNKI #36" in a or "vs CNKI #37" in a]
    assert len(notes) == 2  # 一级 + 二级各一条
    assert "口径差异留痕" in notes[0]
    # 参数留痕仍在（与长度留痕共存）
    assert any("容量裕度 0.35" in a for a in out.calibration.assumptions)


def test_l1_length_calibration_within_margin_no_note(fake_arrays, fake_meta):
    """差异 ≤30% 时不写长度留痕（软校准边界）。

    pipes/secondary 由 seed 与数据决定（与 calibration 无关）——先跑一次取
    生成长度，再以生成值 ±10% 构造标定值（#36/#37 同口径）。
    """
    cal = CalibrationInput(
        source="cnki",
        primary_km=10_000.0,  # 远超生成长度 → 差异接近 -100% → 触发留痕
        secondary_km=990.0,
        capacity_mw=22264.0,
    )
    out = generate_legacy(
        "西安", fake_arrays, fake_meta, seed=123,
        params=LegacyParams(), calibration=cal,
    )
    assert any("vs CNKI #36" in a for a in out.calibration.assumptions)  # 正例：>30% 触发
    gen_km = sum(p["length_m"] for p in out.pipes) / 1000.0
    gen_sec_km = sum(s["length_m"] for s in out.secondary_pipes) / 1000.0
    # 生成值 ±10% 的标定值 → 差异 10% ≤ 30% → 不写留痕
    cal_in = CalibrationInput(
        source="cnki",
        primary_km=max(gen_km * 1.1, 0.001),
        secondary_km=max(gen_sec_km * 1.1, 0.001),
        capacity_mw=22264.0,
    )
    out2 = generate_legacy(
        "西安", fake_arrays, fake_meta, seed=123,
        params=LegacyParams(), calibration=cal_in,
    )
    notes = [a for a in out2.calibration.assumptions
             if "vs CNKI #36" in a or "vs CNKI #37" in a]
    assert notes == []  # 差异在裕度内 → 不留痕
