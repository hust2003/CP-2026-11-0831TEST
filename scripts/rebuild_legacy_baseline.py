"""B2（2026-08-07）——重建 xian-legacy-001 do-nothing 基线场景。

旧版 xian-legacy-001 是 1 区聚合 + 无既有源（S10 §3 警示）——增量口径退化。
重建为与 xian-001 同构的 13 区 + 既有源（existing_sources 逐区）+ legacy
管网 + ``optimization.existing_first``（既有保留下限、最小补缺、储热禁新建）。

用法::

    uv run python scripts/rebuild_legacy_baseline.py                          # 13 区
    uv run python scripts/rebuild_legacy_baseline.py \\
        --scenario-id xian-legacy-54-001 \\
        --composer-dir data/composed/city/cap_54/西安                          # 54 区

数据位置：data/composed 与 data/derived 为 gitignored 派生产物（worktree
内经 symlink 直写主 checkout，同 S2 regenerate 维护记录）。
"""

import argparse
import json
import time

from contracts.scenario import ScenarioModel
from thermanexus.forge.scenario_builder import (
    MultiZoneBuilder,
    build_scenario_from_composer,
)

COMPOSER_CITY = "西安"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="重建 xian-legacy do-nothing 基线场景（existing_first）"
    )
    parser.add_argument(
        "--scenario-id",
        default="xian-legacy-001",
        help="输出场景 ID（写入 data/derived/{id}/scenario.json）",
    )
    parser.add_argument(
        "--composer-dir",
        default=None,
        help="composer 输出目录；缺省推导 data/composed/city/{city}（13 区）",
    )
    args = parser.parse_args()

    t0 = time.perf_counter()
    scenario = build_scenario_from_composer(
        COMPOSER_CITY, builder=MultiZoneBuilder, city_dir=args.composer_dir
    )
    scenario.meta.id = args.scenario_id
    scenario.meta.name = "西安（do-nothing 基线：既有源优先 + 最小补缺）"
    scenario.optimization.existing_first = True

    path = f"data/derived/{args.scenario_id}/scenario.json"
    import pathlib

    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(scenario.model_dump_json(by_alias=True))
    pathlib.Path(path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 读回重新校验（模拟 API _load_scenario 路径）。
    ScenarioModel.model_validate(json.loads(pathlib.Path(path).read_text(encoding="utf-8")))

    n_zones = len(scenario.spatial.zones)
    existing_total = sum(
        sum((z.existing_sources or {}).values()) for z in scenario.spatial.zones
    )
    print(
        f"wrote {path}: n_zones={n_zones} existing_total={existing_total:.1f} MW "
        f"existing_first={scenario.optimization.existing_first} "
        f"wall_s={time.perf_counter() - t0:.1f}"
    )


if __name__ == "__main__":
    main()
