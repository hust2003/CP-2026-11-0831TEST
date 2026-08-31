"""场景 JSON 路径定位（thermasim 本地复刻）。

旧版经 ``thermanexus.api.routes._paths`` 取路径——违反"thermasim 零
thermanexus import"硬规则。此处按相同约定（``data/derived/{scenario_id}/
scenario.json``，``THERMANEXUS_CONFIG_DIR`` 可覆盖根目录）独立实现，
保证进程内组合时路径语义一致。
"""

import os
from pathlib import Path


def _derived_root() -> Path:
    """场景根目录，可通过 ``THERMANEXUS_CONFIG_DIR`` 覆盖（测试隔离用）。"""
    env = os.environ.get("THERMANEXUS_CONFIG_DIR")
    return Path(env) if env else Path("data/derived")


def scenario_path(scenario_id: str) -> Path:
    """场景 JSON 文件路径 ``{derived_root}/{scenario_id}/scenario.json``。"""
    return _derived_root() / scenario_id / "scenario.json"
