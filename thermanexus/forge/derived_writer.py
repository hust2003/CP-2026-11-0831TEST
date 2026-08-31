"""把 thermanexus 优化解写入 ``data/derived/{scenario_id}/``。

``write_derived`` 在优化求解成功后调用，把 ``ScenarioModel`` + LP 容量解
序列化为 thermasim 可读的四份 JSON（sources / pipes / storage / network），
供 ``thermasim.data.derived.load_derived`` 读回。

目录结构（``data/derived/{scenario_id}/``）::

    sources.json     # list[SourceSpec]
    pipes.json       # list[PipeSpec]
    storage.json     # list[StorageSpec]
    network.json     # NetworkDesign
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contracts.scenario import ScenarioModel, TechnoEconomicConfig
from contracts.sim_spec import scenario_to_derived


def write_derived(
    scenario: ScenarioModel,
    capacities: dict[str, float],
    out_dir: str | Path,
    catalogue: TechnoEconomicConfig | None = None,
) -> Path:
    """ScenarioModel + LP 容量解 → derived/{scenario_id}/ 四份 JSON。

    Parameters
    ----------
    scenario : ScenarioModel
        优化后的场景配置。
    capacities : dict[str, float]
        LP 解出的各站点装机 ``{site_id: built_capacity_MW}``。
    out_dir : path
        输出目录（直接在该目录下写四份子文件）。
    catalogue : TechnoEconomicConfig or None
        技术目录默认值。为 ``None`` 时使用硬编码回退。

    Returns
    -------
    Path
        写入的目录路径。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    derived = scenario_to_derived(scenario, capacities, catalogue=catalogue)

    def _write(name: str, data: Any) -> None:
        with open(out / name, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=_json_default)

    _write("sources.json", [s.model_dump() for s in derived.sources])
    _write("pipes.json", [p.model_dump() for p in derived.pipes])
    _write("storage.json", [s.model_dump() for s in derived.storage])
    _write("network.json", derived.network.model_dump())

    return out


def _json_default(obj: Any) -> Any:
    """JSON 序列化兜底（处理 Pydantic 等）。"""
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")
