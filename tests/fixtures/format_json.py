"""格式化 CABR 平台下载的 JSON fixture 文件 (indent=2, UTF-8, LF)."""
from __future__ import annotations

import json
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parent
FILES = ["mteng_params.json", "trnsys_beijing_office.json"]


def format_json(path: Path) -> None:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    size_kb = path.stat().st_size / 1024
    print(f"  {path.name}: {size_kb:.0f} KB")


def main() -> None:
    for name in FILES:
        p = FIXTURE_DIR / name
        if p.exists():
            format_json(p)
        else:
            print(f"  {name}: not found, skipping")


if __name__ == "__main__":
    main()
