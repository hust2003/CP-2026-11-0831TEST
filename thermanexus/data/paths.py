"""场景路径统一管理。所有场景读写都走这里，不硬编码路径。

一个场景的所有派产物都位于 ``data/derived/{scenario_id}/`` 下::

    data/derived/{scenario_id}/
    ├── scenario.json              # 场景定义（seed 锚文件）
    ├── sources.json               # thermasim 桥接
    ├── pipes.json
    ├── storage.json
    ├── network.json
    ├── cache/                     # persistence 缓存
    └── runs/                      # 多次实验运行

根目录可通过 ``THERMANEXUS_CONFIG_DIR`` 环境变量覆盖（测试隔离用），
默认 ``data/derived``。

原位于 ``thermanexus/api/routes/_paths.py``，为消除 orchestration/data
对 api 层的反向依赖而上移（子项目 3 T7）。api 层通过 re-export 保持
``api.routes._paths`` 兼容导入。
"""

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# 根目录
# ---------------------------------------------------------------------------


def _derived_root() -> Path:
    """场景根目录，可通过 ``THERMANEXUS_CONFIG_DIR`` 覆盖。"""
    env = os.environ.get("THERMANEXUS_CONFIG_DIR")
    return Path(env) if env else Path("data/derived")


# ---------------------------------------------------------------------------
# 场景路径
# ---------------------------------------------------------------------------


def scenario_dir(scenario_id: str) -> Path:
    """场景根目录 ``{derived_root}/{scenario_id}/``。"""
    return _derived_root() / scenario_id


def scenario_path(scenario_id: str) -> Path:
    """场景 JSON 文件路径 ``{derived_root}/{scenario_id}/scenario.json``。"""
    return scenario_dir(scenario_id) / "scenario.json"


# ---------------------------------------------------------------------------
# 缓存路径
# ---------------------------------------------------------------------------


def cache_dir(scenario_id: str) -> Path:
    """persistence 缓存目录 ``{derived_root}/{scenario_id}/cache/``。"""
    return scenario_dir(scenario_id) / "cache"


# ---------------------------------------------------------------------------
# 多次运行路径
# ---------------------------------------------------------------------------


def runs_dir(scenario_id: str) -> Path:
    """多次实验运行根目录 ``{derived_root}/{scenario_id}/runs/``。"""
    return scenario_dir(scenario_id) / "runs"


def run_dir(scenario_id: str, run_id: str) -> Path:
    """单次运行目录 ``{derived_root}/{scenario_id}/runs/{run_id}/``。"""
    return runs_dir(scenario_id) / run_id
