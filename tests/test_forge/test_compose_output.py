"""ComposeOutput 加载 npz 热工数组——OPTIONAL 键，旧 npz 兼容。"""

from __future__ import annotations

import numpy as np
import pytest

from thermanexus.forge.compose_output import ComposeOutput


def test_extract_optional_thermal_keys():
    data = {
        "demand_node_id": np.array([1, 2], dtype=np.int32),
        "design_heat_load_kW": np.array([1.0, 2.0], dtype=np.float32),
        "dhw_avg_load_kW": np.array([0.1, 0.2], dtype=np.float32),
        "persons": np.array([10.0, 20.0], dtype=np.float32),
    }
    opt = ComposeOutput._extract_optional(data)
    assert opt["design_heat_load_kW"].tolist() == [1.0, 2.0]
    # float32 无法精确表示 0.1/0.2——用 approx 比数值而非字面量
    assert opt["dhw_avg_load_kW"].tolist() == pytest.approx([0.1, 0.2])
    assert opt["persons"].tolist() == [10.0, 20.0]

    missing = ComposeOutput._extract_optional({})
    assert missing["design_heat_load_kW"] is None
    assert missing["dhw_avg_load_kW"] is None
    assert missing["persons"] is None
