"""读取 thermanexus 写入的 derived 数据（热源/管网/储热设计）→ DerivedDesign。

derived 目录结构（``data/derived/{scenario_id}/``）::

    sources.json     # list[SourceSpec]
    pipes.json       # list[PipeSpec]
    storage.json     # list[StorageSpec]
    network.json     # NetworkDesign

缺失文件用空列表 / 默认 ``NetworkDesign`` 兜底，保证无 thermanexus 设计时
也能跑（配合 ``default_design``）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contracts.sim_spec import (
    DerivedDesign,
    NetworkDesign,
    PipeSpec,
    SourceSpec,
    StorageSpec,
)


def _load_json(path: Path) -> dict[str, Any] | list[Any]:
    with open(path, encoding="utf-8") as f:
        data: dict[str, Any] | list[Any] = json.load(f)
        return data


def load_derived(
    scenario_id: str,
    *,
    derived_root: str | Path = "data/derived",
) -> DerivedDesign:
    """读 ``derived/{scenario_id}/`` → DerivedDesign。

    缺失文件用空列表 / 默认 ``NetworkDesign`` 兜底。
    """
    root = Path(derived_root) / scenario_id

    sources: list[SourceSpec] = []
    pipes: list[PipeSpec] = []
    storage: list[StorageSpec] = []
    network = NetworkDesign()

    sources_path = root / "sources.json"
    if sources_path.is_file():
        raw = _load_json(sources_path)
        sources = [SourceSpec(**item) for item in raw]  # type: ignore[arg-type]

    pipes_path = root / "pipes.json"
    if pipes_path.is_file():
        raw = _load_json(pipes_path)
        pipes = [PipeSpec(**item) for item in raw]  # type: ignore[arg-type]

    storage_path = root / "storage.json"
    if storage_path.is_file():
        raw = _load_json(storage_path)
        storage = [StorageSpec(**item) for item in raw]  # type: ignore[arg-type]

    network_path = root / "network.json"
    if network_path.is_file():
        raw = _load_json(network_path)
        network = NetworkDesign(**raw)  # type: ignore[arg-type]

    return DerivedDesign(
        scenario_id=scenario_id,
        city="",
        pipes=pipes,
        sources=sources,
        storage=storage,
        network=network,
    )
