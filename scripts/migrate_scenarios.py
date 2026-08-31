"""一次性迁移脚本：将场景 JSON 从 data/composed/{id}.json 移到 data/derived/{id}/scenario.json。

执行后：
- 旧文件被删除
- 新目录结构就绪
- 打印迁移清单

用法::

    uv run python scripts/migrate_scenarios.py        # 执行迁移
    uv run python scripts/migrate_scenarios.py --dry-run  # 仅预览
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

# ``scripts/`` is not a package — make the project root importable.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# 排除在这些目录中的文件（composer 空间产出，不是场景 JSON）
_EXCLUDE_FILES = {"cities.json"}
_EXCLUDE_PREFIXES = ("city/", "cmab/", "osm-svg/")


def _is_scenario_file(path: Path) -> bool:
    """判断 data/composed/ 下的 json 文件是否为场景 JSON（需要迁移的）。"""
    if path.name in _EXCLUDE_FILES:
        return False
    if not path.name.endswith(".json"):
        return False
    # 场景 JSON 必须有 meta.id 字段
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return isinstance(data, dict) and "meta" in data and "id" in data.get("meta", {})
    except (json.JSONDecodeError, UnicodeDecodeError):
        return False


def _migrate(scenario_path: Path, dry_run: bool = False) -> dict[str, str]:
    """迁移单个场景文件。返回 {"old": ..., "new": ..., "status": ...}。"""
    scenario_id = scenario_path.stem
    new_dir = _PROJECT_ROOT / "data" / "derived" / scenario_id
    new_path = new_dir / "scenario.json"

    if new_path.exists():
        return {
            "old": str(scenario_path),
            "new": str(new_path),
            "status": "SKIP (target exists)",
        }

    if dry_run:
        return {
            "old": str(scenario_path),
            "new": str(new_path),
            "status": "DRY-RUN",
        }

    new_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(scenario_path), str(new_path))

    return {
        "old": str(scenario_path),
        "new": str(new_path),
        "status": "MOVED",
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Migrate scenario JSONs from data/composed/ to data/derived/{id}/",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview without moving files")
    args = parser.parse_args()

    composed_dir = _PROJECT_ROOT / "data" / "composed"
    if not composed_dir.exists():
        print(f"ERROR: {composed_dir} does not exist", file=sys.stderr)
        sys.exit(1)

    # 找出所有需要迁移的场景 JSON
    candidates = sorted(p for p in composed_dir.iterdir() if _is_scenario_file(p))

    if not candidates:
        print("No scenario files to migrate.")
        return

    print(f"\n{'=' * 70}")
    print(f"Scenario migration {'(DRY RUN) ' if args.dry_run else ''}— {len(candidates)} file(s)")
    print(f"{'=' * 70}\n")

    results = []
    for path in candidates:
        result = _migrate(path, dry_run=args.dry_run)
        results.append(result)
        print(f"  {path.name:40s} → {result['new']}")
        print(f"    status: {result['status']}")

    # 统计
    moved = sum(1 for r in results if r["status"] == "MOVED")
    skipped = sum(1 for r in results if "SKIP" in r["status"])
    print(f"\n{'=' * 70}")
    print(f"Summary: {moved} moved, {skipped} skipped, {len(results)} total")
    print(f"{'=' * 70}\n")


if __name__ == "__main__":
    main()
