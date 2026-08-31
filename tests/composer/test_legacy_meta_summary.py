"""legacy_network 摘要写入 {city}_meta.json 的测试。"""

import json

from composer.legacy_generator import write_legacy_meta_summary


def _write_compose_meta(base, city="西安", **extra):
    city_dir = base / city
    city_dir.mkdir(parents=True, exist_ok=True)
    meta = {"city": city, "n_buildings": 5, "climate_zone": "2", **extra}
    p = city_dir / f"{city}_meta.json"
    p.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return p


def _write_legacy_meta(base, city="西安"):
    city_dir = base / city
    city_dir.mkdir(parents=True, exist_ok=True)
    doc = {
        "coverage_pct": 84.8,
        "network": {"pipes": [{"length_m": 1500.0}, {"length_m": 1400.0}]},
        "existing_sources": {
            "0": {"coal_chp": 1.0},
            "1": {"gas_boiler": 2.0, "coal_boiler": 3.0},
        },
        "substations": [{"id": "a"}, {"id": "b"}],
    }
    p = city_dir / f"{city}_legacy_meta.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return p


def test_write_legacy_meta_summary_writes_summary(tmp_path):
    _write_compose_meta(tmp_path)
    _write_legacy_meta(tmp_path)

    out = write_legacy_meta_summary(tmp_path, "西安")

    assert out == tmp_path / "西安" / "西安_meta.json"
    meta = json.loads(out.read_text(encoding="utf-8"))
    assert meta["legacy_network"] == {
        "primary_pipes_km": 2.9,   # 2900 m / 1000
        "n_sources": 3,             # 1 + 2 条 zone×tech 记录
        "n_substations": 2,
        "coverage_pct": 84.8,
    }
    # 原字段保留，不破坏 compose 产物
    assert meta["n_buildings"] == 5


def test_write_legacy_meta_summary_missing_legacy_noop(tmp_path):
    """无 legacy 文件 → 返回 None，meta 不被创建/改动。"""
    _write_compose_meta(tmp_path)
    assert write_legacy_meta_summary(tmp_path, "西安") is None
    # meta 内容原样（无 legacy_network 键）
    meta = json.loads(
        (tmp_path / "西安" / "西安_meta.json").read_text(encoding="utf-8")
    )
    assert "legacy_network" not in meta


def test_write_legacy_meta_summary_missing_meta_noop(tmp_path):
    _write_legacy_meta(tmp_path)
    assert write_legacy_meta_summary(tmp_path, "西安") is None


def test_write_legacy_meta_summary_idempotent(tmp_path):
    _write_compose_meta(tmp_path)
    _write_legacy_meta(tmp_path)
    write_legacy_meta_summary(tmp_path, "西安")
    write_legacy_meta_summary(tmp_path, "西安")
    meta = json.loads(
        (tmp_path / "西安" / "西安_meta.json").read_text(encoding="utf-8")
    )
    assert meta["legacy_network"]["n_substations"] == 2  # 不累积
