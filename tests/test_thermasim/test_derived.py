"""thermasim.data.derived — load_derived 读取 derived 目录 → DerivedDesign。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from contracts.sim_spec import (
    DerivedDesign,
    NetworkDesign,
    PipeSpec,
    SourceSpec,
    StorageSpec,
)
from thermasim.data.derived import load_derived


# ===========================================================================
# Helpers
# ===========================================================================


def _write_json(path: Path, obj: object) -> None:
    """写 JSON 文件（自动创建父目录）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


# ===========================================================================
# Tests
# ===========================================================================


class TestLoadDerived:
    """load_derived: 缺失文件兜底 + extra="ignore"。"""

    def test_load_derived_full(self, tmp_path: Path) -> None:
        """四个文件齐全 → 全部正确解析。"""
        _write_json(
            tmp_path / "scn" / "sources.json",
            [
                {
                    "source_id": "s1",
                    "node": "0",
                    "technology": "gas_boiler",
                    "capacity_MW": 5.0,
                    "cop_or_efficiency": 0.9,
                }
            ],
        )
        _write_json(
            tmp_path / "scn" / "pipes.json",
            [
                {
                    "pipe_id": "p1",
                    "from_node": "0",
                    "to_node": "1",
                    "length_m": 100.0,
                    "diameter_mm": 200.0,
                }
            ],
        )
        _write_json(
            tmp_path / "scn" / "storage.json",
            [
                {
                    "storage_id": "st1",
                    "node": "0",
                    "capacity_MWh": 10.0,
                    "power_MW": 2.0,
                }
            ],
        )
        _write_json(
            tmp_path / "scn" / "network.json",
            {},  # NetworkDesign 全可选，默认即可
        )

        result = load_derived("scn", derived_root=tmp_path)

        assert isinstance(result, DerivedDesign)
        assert result.scenario_id == "scn"
        assert result.sources == [
            SourceSpec(
                source_id="s1",
                node="0",
                technology="gas_boiler",
                capacity_MW=5.0,
                cop_or_efficiency=0.9,
            )
        ]
        assert result.pipes == [
            PipeSpec(
                pipe_id="p1",
                from_node="0",
                to_node="1",
                length_m=100.0,
                diameter_mm=200.0,
            )
        ]
        assert result.storage == [
            StorageSpec(
                storage_id="st1",
                node="0",
                capacity_MWh=10.0,
                power_MW=2.0,
            )
        ]
        assert result.network == NetworkDesign()

    def test_load_derived_missing_sources_tolerated(self, tmp_path: Path) -> None:
        """缺 sources.json → sources=[]，其他照常解析（覆盖 is_file() False 分支）。"""
        _write_json(
            tmp_path / "scn" / "pipes.json",
            [
                {
                    "pipe_id": "p1",
                    "from_node": "0",
                    "to_node": "1",
                    "length_m": 100.0,
                    "diameter_mm": 200.0,
                }
            ],
        )
        _write_json(
            tmp_path / "scn" / "storage.json",
            [{"storage_id": "st1", "node": "0", "capacity_MWh": 10.0, "power_MW": 2.0}],
        )
        _write_json(tmp_path / "scn" / "network.json", {})

        result = load_derived("scn", derived_root=tmp_path)

        assert result.sources == []
        assert len(result.pipes) == 1
        assert len(result.storage) == 1
        assert result.network == NetworkDesign()

    def test_load_derived_all_missing(self, tmp_path: Path) -> None:
        """目录不存在 → 全空列表 + 默认 NetworkDesign，不抛异常。"""
        result = load_derived("empty", derived_root=tmp_path)

        assert isinstance(result, DerivedDesign)
        assert result.scenario_id == "empty"
        assert result.sources == []
        assert result.pipes == []
        assert result.storage == []
        assert result.network == NetworkDesign()

    def test_load_derived_extra_json_keys_ignored(self, tmp_path: Path) -> None:
        """sources.json 含未知字段 → extra="ignore" 静默丢弃，正常解析。"""
        _write_json(
            tmp_path / "scn" / "sources.json",
            [
                {
                    "source_id": "s1",
                    "node": "0",
                    "technology": "gas_boiler",
                    "capacity_MW": 5.0,
                    "cop_or_efficiency": 0.9,
                    "bogus_field": 999,  # 未知字段
                }
            ],
        )
        _write_json(tmp_path / "scn" / "pipes.json", [])
        _write_json(tmp_path / "scn" / "storage.json", [])
        _write_json(tmp_path / "scn" / "network.json", {})

        result = load_derived("scn", derived_root=tmp_path)

        assert len(result.sources) == 1
        assert result.sources[0].source_id == "s1"
        assert result.sources[0].capacity_MW == 5.0
        # 未知字段被忽略，不会出现在模型上
        assert not hasattr(result.sources[0], "bogus_field")
