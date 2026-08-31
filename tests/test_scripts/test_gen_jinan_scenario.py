"""S1a 济南/成都场景生成器——路径/元数据/字段完整性测试（不触发 LP，快）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def test_output_dir_name_matches_meta_id() -> None:
    """meta.id 必须等于输出目录名（CLAUDE.md 场景 404 陷阱）。"""
    from scripts.gen_jinan_scenario import output_id_from_slug

    assert output_id_from_slug("济南") == "jinan-small-city-001"


def test_output_dir_name_matches_meta_id_chengdu() -> None:
    """成都 → chengdu-new-build-001（南方新建 greenfield 场景规范 id）。"""
    from scripts.gen_jinan_scenario import output_id_from_slug

    assert output_id_from_slug("成都") == "chengdu-new-build-001"


def _minimal_raw() -> dict[str, Any]:
    """最小场景 JSON 骨架（结构与 model_dump_json(by_alias=True) 对齐）。"""
    return {
        "meta": {
            "id": "chengdu-001",
            "name": "成都",
            "city_type": "retrofit",
            "description": "旧描述",
        },
        "city_type": "northern_large",
        "legacy_network": None,
        "substations": [],
        "spatial": {"zones": [{"id": "0", "existing_sources": {}}]},
    }


def test_apply_greenfield_marks_meta_and_config() -> None:
    """greenfield 改写：meta.city_type + 配置层 city_type（C15）+ 口径标注。"""
    from scripts.gen_jinan_scenario import apply_greenfield

    out = apply_greenfield(_minimal_raw())
    assert out["meta"]["city_type"] == "greenfield"
    assert out["city_type"] == "southern_new"
    assert "greenfield" in out["meta"]["description"]
    assert "南方新建" in out["meta"]["description"]


def test_apply_greenfield_clears_legacy_assets() -> None:
    """greenfield 改写：置空 legacy 管网/换热站/既有热源（零既有资产语义）。"""
    from scripts.gen_jinan_scenario import apply_greenfield

    raw = _minimal_raw()
    raw["legacy_network"] = {"pipes": [{"from_zone": "0", "to_zone": "1"}]}
    raw["substations"] = [{"id": "s1", "zone_id": "0"}]
    raw["spatial"]["zones"][0]["existing_sources"] = {"coal_chp": 439.8}
    out = apply_greenfield(raw)
    assert out["legacy_network"] is None
    assert out["substations"] == []
    assert out["spatial"]["zones"][0]["existing_sources"] == {}


def test_generated_json_roundtrips(tmp_path: Path) -> None:
    """生成的 scenario.json 可被 json.load 且含 meta.id。"""
    from scripts.gen_jinan_scenario import finalize_scenario_json

    raw = {"meta": {"id": "jinan-small-city-001"}, "zones": []}
    finalize_scenario_json(raw, tmp_path / "jinan-small-city-001")
    loaded = json.loads((tmp_path / "jinan-small-city-001" / "scenario.json").read_text())
    assert loaded["meta"]["id"] == "jinan-small-city-001"


def test_canonicalize_id_rewrites_builder_id() -> None:
    """builder 原始 id（jinan-001）回正为规范 id（jinan-small-city-001）。"""
    from scripts.gen_jinan_scenario import _canonicalize_id

    assert _canonicalize_id("jinan-001", "jinan-small-city-001") == "jinan-small-city-001"


def test_canonicalize_id_is_idempotent() -> None:
    """规范 id 已一致时原样返回（幂等）。"""
    from scripts.gen_jinan_scenario import _canonicalize_id

    assert (
        _canonicalize_id("jinan-small-city-001", "jinan-small-city-001")
        == "jinan-small-city-001"
    )


def test_validate_city_greenfield_requires_flag_for_new_build() -> None:
    """成都（id 含 new-build）不带 --greenfield 必须报错——防止语义矛盾场景。"""
    import pytest

    from scripts.gen_jinan_scenario import validate_city_greenfield

    with pytest.raises(ValueError, match="new-build"):
        validate_city_greenfield("成都", greenfield=False)


def test_validate_city_greenfield_accepts_flag_for_new_build() -> None:
    """成都 + --greenfield 合法（既有 CLI 用法保持不变）。"""
    from scripts.gen_jinan_scenario import validate_city_greenfield

    validate_city_greenfield("成都", greenfield=True)


def test_validate_city_greenfield_jinan_without_flag_ok() -> None:
    """济南（retrofit 场景）不带 --greenfield 必须仍工作。"""
    from scripts.gen_jinan_scenario import validate_city_greenfield

    validate_city_greenfield("济南", greenfield=False)


def test_default_timeout_per_city() -> None:
    """--timeout 缺省时按 city 分档：成都 7200（2h）/ 济南 1800。"""
    from scripts.gen_jinan_scenario import resolve_timeout

    assert resolve_timeout("成都", None) == 7200
    assert resolve_timeout("济南", None) == 1800


def test_explicit_timeout_overrides_city_default() -> None:
    """显式 --timeout 优先于 city 分档默认值。"""
    from scripts.gen_jinan_scenario import resolve_timeout

    assert resolve_timeout("成都", 1800) == 1800
    assert resolve_timeout("济南", 7200) == 7200
