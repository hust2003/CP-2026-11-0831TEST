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

实现已上移至 :mod:`thermanexus.data.paths`（子项目 3 T7——消除
orchestration/data 对 api 层的反向依赖）；本模块仅 re-export，保持
既有 ``api.routes._paths`` 导入零改动。
"""

from thermanexus.data.paths import (
    _derived_root,
    cache_dir,
    run_dir,
    runs_dir,
    scenario_dir,
    scenario_path,
)

__all__ = [
    "_derived_root",
    "scenario_dir",
    "scenario_path",
    "cache_dir",
    "runs_dir",
    "run_dir",
]
