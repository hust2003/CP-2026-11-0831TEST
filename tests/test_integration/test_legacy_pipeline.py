"""Task 12 — 全链路集成：compose 产物 → legacy → scenario → LP。

西安/虚拟小城 compose 产物不保证存在（CI 环境），缺数据时 SKIP。
"""

import json
import shutil
from pathlib import Path

import pytest


def _build_legacy_and_assert(city: str, city_dir: Path, tmp_path: Path) -> Path:
    """公共流程：生成 legacy → 断言结构 → 写盘到 tmp 隔离目录 → 返回 work_dir。

    tmp 目录隔离——绝不写共享 compose 目录：实测 legacy_meta.json 会改变
    依赖该目录的其它测试结果（如 peak_design_baseline 的 LP 断言），故在
    ``tmp_path`` 下重建城市目录（复制 npz + meta.json；gpkg 243MB 不复制，
    ComposeOutput 对缺失 gpkg 安全降级为无 pipe_candidates），generate_legacy
    与 ``write_legacy_meta`` 全部落在 tmp_path 内，共享目录零残留。
    """
    from composer.legacy_generator import (
        LegacyParams,
        build_calibration,
        generate_legacy,
        load_compose_arrays,
        write_legacy_meta,
    )

    work_dir = tmp_path / city
    work_dir.mkdir()
    shutil.copyfile(city_dir / f"{city}.npz", work_dir / f"{city}.npz")
    shutil.copyfile(city_dir / f"{city}_meta.json", work_dir / f"{city}_meta.json")

    meta = json.loads((work_dir / f"{city}_meta.json").read_text(encoding="utf-8"))
    arrays = load_compose_arrays(work_dir, city)
    out = generate_legacy(
        city,
        arrays,
        meta,
        seed=int(meta["random_seed"]),
        params=LegacyParams(),
        calibration=build_calibration(city),
    )
    assert out.remaining_capacity  # C17 数据非空
    assert all(r > 0 for r in out.remaining_capacity)
    # out_dir 参数是城市目录的父目录——落盘到 tmp_path/{city}/{city}_legacy_meta.json
    write_legacy_meta(work_dir.parent, out)
    return work_dir


def test_xian_legacy_pipeline(tmp_path):
    """西安（已 compose）：legacy 生成 → scenario 组装 → 投资 LP 可解、C17 激活。"""
    city = "西安"
    city_dir = Path("data/composed/city") / city
    if not (city_dir / f"{city}_meta.json").exists():
        pytest.skip("西安 compose output not present")
    work_dir = _build_legacy_and_assert(city, city_dir, tmp_path)

    # 西安 compose 分区 13 个（zone_partition.n_zones=13）——SingleZoneBuilder
    # 聚合为单 zone 后 legacy 整数 zone id 无法逐区映射（existing_sources 空），
    # 用 MultiZoneBuilder 保持 0..K-1 对齐（对齐 Task 8 多 zone 测试约定）。
    from thermanexus.forge import MultiZoneBuilder, build_scenario_from_composer

    scenario = build_scenario_from_composer(
        city, builder=MultiZoneBuilder, city_dir=work_dir
    )
    assert scenario.legacy_network is not None
    assert scenario.legacy_network.per_zone_remaining_capacity_mw is not None
    assert any(z.existing_sources for z in scenario.spatial.zones)

    scen_path = tmp_path / "xian.json"
    scen_path.write_text(
        scenario.model_dump_json(by_alias=True, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    from thermanexus.data.pipeline import run_scenario_pipeline

    result = run_scenario_pipeline(city, scenario_path=scen_path)
    assert result.model_input.existing_pipe_capacity is not None

    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    model = build_investment_model(result.config, result.model_input)
    assert hasattr(model, "_legacy_capacity")  # C17 数据已注入
    sol = solve(model)
    assert sol.status == "optimal"


def test_virtual_city_legacy_pipeline(tmp_path):
    """虚拟小城（若已 compose）：L2 路径——无 CNKI 命中 → source == virtual。"""
    city = "virtual-small-001"
    city_dir = Path("data/composed/virtual") / city
    if not (city_dir / f"{city}_meta.json").exists():
        pytest.skip("virtual-small-001 compose output not present")
    from composer.legacy_generator import build_calibration

    cal = build_calibration(city)
    assert cal.source == "virtual"  # L2：无 CNKI 数据
    _build_legacy_and_assert(city, city_dir, tmp_path)
