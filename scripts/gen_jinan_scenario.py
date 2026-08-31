"""S1a — 济南/成都场景 forge 生成器（compose 已完成，仅需 forge → LP 校验）。

背景（spec 2026-08-13-experiment-source-completion §S1a）：济南 compose 产物
（``data/composed/city/济南/``，gpkg+npz，26 万栋 ≈ 西安一半规模）已就绪；成都
compose 由 ``scripts/sbatch_compose_chengdu_greenfield.sbatch`` 重跑（812K 栋，
OPTICS ~3-4h，既有 npz 缺逐栋热工数组须 --force 刷新）。本脚本重放 forge 管线
重建场景：

- 生成：``build_scenario_from_composer(..., builder=MultiZoneBuilder)`` →
  写 ``data/derived/{out_id}/scenario.json``（与 API ``_save_scenario`` 同格式：
  ``model_dump_json(by_alias=True)`` + ``json.dumps(ensure_ascii=False, indent=2)``）
- 校验：读回 ``ScenarioModel.model_validate`` + 投资 LP 求解（``run_scenario_pipeline``
  → ``build_investment_model`` → ``solve``），断言 status ∈ {"ok", "optimal"}

legacy 改造约束（既有热源 + legacy 管网，仿 xian-legacy 生成路径）由 composer 数据
携带，forge 构建器原样保留——本脚本不额外改写；``--greenfield`` 时清空（见
``apply_greenfield``）。

构建器产出 ``meta.id``（``_city_slug`` 表：济南 → "jinan-001"，成都 → "chengdu-001"）
——脚本回正为规范 id（济南 → ``jinan-small-city-001``，成都 → ``chengdu-new-build-001``，
消费方路径约定依赖它，CLAUDE.md 场景 404 陷阱）。

greenfield 口径（回退路径，spec §6 待决 4）：compose 无 greenfield flag——既有资产
由独立 legacy 层（``composer legacy`` 写 ``*_legacy_meta.json``）注入，成都无 legacy
层，forge 产物本就零资产；``--greenfield`` 仅显式置空 + 标注口径（防御未来 legacy
层加入）：

- ``meta.city_type``: "retrofit" → "greenfield"（ScenarioMeta Literal）
- 配置层 ``city_type``: "northern_large" → "southern_new"（C15 城市场景约束按此
  解锁全类型热源——否则绿色基线仍受分布式容量占比约束）
- ``legacy_network``/``substations``/zone ``existing_sources`` 置空
- ``meta.description`` 追加口径标注

求解加速（沿用 ``scripts/regenerate_scenarios_s2.py``，2026-08-06 profiling 结论）：
``_patch_solver_factory`` 注入 HiGHS IPM（内点法，退化 LP 远快于默认 dual simplex）
+ 钉死 threads=8 限流。

用法::

    uv run python scripts/gen_jinan_scenario.py                           # 济南 retrofit
    uv run python scripts/gen_jinan_scenario.py --city 成都 --greenfield  # 成都 greenfield（强制）
    uv run python scripts/gen_jinan_scenario.py --skip-verify             # 只生成不校验（调试）
    uv run python scripts/gen_jinan_scenario.py --timeout 1800            # 放宽求解时限（默认分档）

产出: ``data/derived/jinan-small-city-001/scenario.json`` /
      ``data/derived/chengdu-new-build-001/scenario.json``
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from contracts.scenario import ScenarioModel  # noqa: E402
from thermanexus.forge.scenario_builder import (  # noqa: E402
    MultiZoneBuilder,
    build_scenario_from_composer,
)

# composer 城市 → 规范场景 id（消费方路径约定依赖，CLAUDE.md 场景 404 陷阱）。
_CITIES: dict[str, str] = {
    "济南": "jinan-small-city-001",
    "成都": "chengdu-new-build-001",
}

_DEFAULT_CITY = "济南"

# 求解时限按 city 分档（xian 投资 LP 基线 ~342 s；济南同量级 1800 足够）。
# 成都 812K 栋 20+ zones——允许更长（plan Task 2 Step 3：2h 内出解即可），
# 否则默认 1800 会在 30min 超时浪费后才失败。
_DEFAULT_TIMEOUT_BY_CITY: dict[str, int] = {"济南": 1800, "成都": 7200}
_THREADS = 8


def resolve_timeout(city: str, timeout: int | None) -> int:
    """投资 LP 求解时限：显式 ``--timeout`` 优先，否则按 city 分档（成都 7200 / 济南 1800）。"""
    if timeout is not None:
        return timeout
    return _DEFAULT_TIMEOUT_BY_CITY[city]


def validate_city_greenfield(city: str, greenfield: bool) -> None:
    """city↔greenfield 耦合校验：规范场景 id 含 "new-build"（南方新建）必须 greenfield 口径。

    否则产出语义矛盾场景（id 含 new-build 但 meta 说 retrofit），verify 全绿也无法暴露
    ——此校验在 build()/verify() 之前执行。
    """
    if "new-build" in output_id_from_slug(city) and not greenfield:
        raise ValueError(
            f"城市 {city!r} 的规范场景 id 含 'new-build'（南方新建），必须搭配 "
            "--greenfield 生成（零既有资产 + meta/配置层口径标注）"
        )


def out_dir_for(city: str) -> Path:
    """composer 城市 → 输出目录（``data/derived/{规范 id}/``）。"""
    return _PROJECT_ROOT / "data" / "derived" / output_id_from_slug(city)


def _patch_solver_factory(threads: int = _THREADS) -> None:
    """把 appsi_highs 默认求解器注入为 IPM（内点法）+ 有限线程。

    冗余幂等（solve() 已默认 IPM + threads=8，见 thermanexus/optimization/
    solver.py ``solve()``：工厂创建后无条件覆盖 ``solver.options["solver"]=
    "ipm"`` 与 ``threads=8``），保留仅为对齐 scripts/regenerate_scenarios_s2.py
    先例/显式钉死线程。仅脚本进程内生效（solve() 内部
    ``pyo.SolverFactory("appsi_highs")`` 拿到的是这里 patch 后的实例）。
    """
    import pyomo.environ as pyo

    _orig_factory = pyo.SolverFactory

    def _factory(name: str, *args: Any, **kwargs: Any) -> Any:
        solver = _orig_factory(name, *args, **kwargs)
        if name == "appsi_highs":
            solver.options["solver"] = "ipm"
            solver.options["threads"] = max(1, threads)
        return solver

    pyo.SolverFactory = _factory  # type: ignore[method-assign]


def output_id_from_slug(slug: str) -> str:
    """composer 城市目录 → 场景 id（济南 → jinan-small-city-001，成都 → chengdu-new-build-001）。"""
    if slug not in _CITIES:
        raise ValueError(
            f"未知 composer 城市 slug: {slug!r}（当前支持 {sorted(_CITIES)}）"
        )
    return _CITIES[slug]


def finalize_scenario_json(raw: dict[str, Any], out_dir: Path) -> Path:
    """按项目格式落盘 scenario.json（与 API _save_scenario 同格式）。"""
    # worktree 经 symlink 直写主 checkout 时，目标目录未预建则 symlink 悬空，
    # mkdir 会 FileExistsError（job 3811 实测）——先 resolve 到真实目标。
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "scenario.json"
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def apply_greenfield(raw: dict[str, Any]) -> dict[str, Any]:
    """场景 JSON → greenfield 口径改写（compose 无 greenfield flag 的回退路径）。

    在 ``model_dump_json(by_alias=True)`` 产出的字典上改写（Pydantic 模型太重，
    测试不便）；键名与序列化输出对齐。随后 build() 会重新
    ``ScenarioModel.model_validate``——类型/枚举非法立即暴露。

    改写项（见模块 docstring "greenfield 口径"）：
    - ``meta.city_type`` → "greenfield"，``meta.description`` 标注口径
    - 配置层 ``city_type`` → "southern_new"（C15 解锁全类型热源）
    - ``legacy_network`` → None，``substations`` → []，zone ``existing_sources`` → {}
    """
    meta = raw["meta"]
    meta["city_type"] = "greenfield"
    meta["description"] = (
        f"{meta.get('name', '')} 南方新建 greenfield 口径：零既有热源/管网"
        "（compose 城市数据 + forge 生成，不注入 legacy 资产），供热规划寻优。"
    )
    raw["city_type"] = "southern_new"
    raw["legacy_network"] = None
    raw["substations"] = []
    for zone in raw["spatial"]["zones"]:
        zone["existing_sources"] = {}
    return raw


def _canonicalize_id(raw_id: str, out_id: str) -> str:
    """builder 原始 id 与目标规范 id 对齐；不同则回正并打印注记，相同则原样返回。

    build() 对 builder 产出（如 "jinan-001"，``_city_slug`` 表）与消费方路径
    约定的规范 id（如 "jinan-small-city-001"，CLAUDE.md 场景 404 陷阱）对齐。
    """
    if raw_id != out_id:
        print(f"  note: builder meta.id={raw_id!r} -> canonical {out_id!r}")
        return out_id
    return raw_id


def build(city: str = _DEFAULT_CITY, greenfield: bool = False) -> Path:
    """forge 重生成并落盘，返回 scenario.json 路径（构建走全量 Pydantic 校验）。

    Parameters
    ----------
    city : str
        Composer 城市名（济南/成都），见 ``_CITIES`` 表。
    greenfield : bool
        True 时按 greenfield 口径改写（``apply_greenfield``）。
    """
    out_id = output_id_from_slug(city)
    scenario = build_scenario_from_composer(city, builder=MultiZoneBuilder)
    scenario.meta.id = _canonicalize_id(scenario.meta.id, out_id)

    data = json.loads(scenario.model_dump_json(by_alias=True))
    if greenfield:
        data = apply_greenfield(data)
    path = finalize_scenario_json(data, out_dir_for(city))

    # 读回重新校验（模拟 API _load_scenario 路径）。
    ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
    print(
        f"  wrote {path}: zones={len(scenario.spatial.zones)} "
        f"pipes={len(scenario.spatial.network.pipes)}"
    )
    return path


def _verify_lp(timeout_s: int, city: str) -> dict[str, Any]:
    """投资 LP 求解（/optimize 同路径，求解器经 _patch_solver_factory 注入 IPM）。"""
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    out_id = output_id_from_slug(city)
    scenario_path = out_dir_for(city) / "scenario.json"
    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(scenario_id=out_id, scenario_path=scenario_path)
    model = build_investment_model(pipeline.config, pipeline.model_input)
    result = solve(model, solver_timeout_s=timeout_s)
    return {
        "status": result.status,
        "objective": result.objective,
        "solver_time_s": round(result.solver_time_s, 2),
        "wall_time_s": round(time.perf_counter() - t0, 2),
    }


def verify(timeout_s: int, city: str = _DEFAULT_CITY, greenfield: bool = False) -> dict[str, Any]:
    """契约校验 + 投资 LP 校验；LP 非 optimal（不可行/超时）以 SystemExit 失败退出。"""
    out_id = output_id_from_slug(city)
    raw = json.loads((out_dir_for(city) / "scenario.json").read_text(encoding="utf-8"))
    parsed = ScenarioModel.model_validate(raw)  # 契约校验
    assert parsed.meta.id == out_id, f"meta.id 非规范值: {parsed.meta.id!r}"
    if greenfield:
        assert parsed.meta.city_type == "greenfield", (
            f"greenfield 口径校验失败: meta.city_type={parsed.meta.city_type!r}"
        )
        # 配置层 city_type 是 C15 解锁全类型热源的唯一目的，LP 校验永远无法暴露此字段错误。
        assert parsed.city_type == "southern_new", (
            f"greenfield 口径校验失败: 配置层 city_type={parsed.city_type!r}（应为 southern_new）"
        )
        assert parsed.legacy_network is None and not parsed.substations, (
            "greenfield 口径校验失败: legacy_network/substations 未置空"
        )
        assert all(not z.existing_sources for z in parsed.spatial.zones), (
            "greenfield 口径校验失败: zone existing_sources 未全空（应为零既有热源）"
        )

    _patch_solver_factory(threads=_THREADS)  # 校验前注入 IPM（脚本进程内）
    print(
        f"  验证通过: {out_id} zones={len(parsed.spatial.zones)}；投资 LP 求解中（IPM）...",
        flush=True,
    )
    stat = _verify_lp(timeout_s, city)
    if stat["status"] not in ("ok", "optimal"):
        raise SystemExit(
            f"ERROR: 投资 LP status={stat['status']}——投资 LP 不可行/超时（{stat}）"
        )
    print(
        f"  LP ok: status={stat['status']} objective={stat['objective']:,.0f} "
        f"solver_time_s={stat['solver_time_s']} wall_time_s={stat['wall_time_s']}"
    )
    return stat


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--city",
        choices=sorted(_CITIES),
        default=_DEFAULT_CITY,
        help=f"composer 城市（默认 {_DEFAULT_CITY}）",
    )
    parser.add_argument(
        "--greenfield",
        action="store_true",
        help="greenfield 口径：零既有资产 + meta/配置层 city_type 标注（南方新建）",
    )
    parser.add_argument(
        "--skip-verify", action="store_true", help="生成后不跑投资 LP（调试）"
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=None,
        help="投资 LP 求解时限秒（默认按 city：成都 7200 / 济南 1800）",
    )
    args = parser.parse_args()

    validate_city_greenfield(args.city, args.greenfield)
    timeout = resolve_timeout(args.city, args.timeout)

    path = build(args.city, greenfield=args.greenfield)
    if args.skip_verify:
        print(f"跳过 LP 校验（--skip-verify）；产物: {path}")
        return 0
    verify(timeout, args.city, greenfield=args.greenfield)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
