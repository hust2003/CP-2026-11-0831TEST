# building_stats 消费一期（npz 逐栋数组 + 跨源负荷校验）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 building_stats 从预备数据变为被消费的证据——逐栋设计热负荷/DHW/persons 落 npz（优化输入链）+ qf 静态 vs 1R1C 物理需求跨源校验报告（讲座"不能按最高负荷直接取值"的定量证据）。

**Architecture:** composer 侧 `_write_matrices` 向量化推导 3 个逐栋数组（与 `_compute_building_stats` 同口径，zone 和自洽）；forge `ComposeOutput` 以 OPTIONAL 键声明（旧 npz 兼容）；`thermanexus/analysis/building_load_validation.py` 纯函数做跨源对比；两个脚本负责 npz 增量重生成与报告产出。LP/gpkg/forge 装配代码零改动。

**Tech Stack:** numpy/pandas/geopandas（composer）、Pydantic（forge）、matplotlib（脚本出图）、pytest TDD。

**规格偏差（相对 spec §3.3，已在设计阶段裁定）：** 按类型需求曲线不修改 `generate_demand_profiles`（避免热函数触碰与位级风险），改为**新增独立函数** `generate_type_demand_profiles`（按类型过滤 zone 副本复用既有函数，总计算量不变）。输出与 spec 意图一致。

**规格：** `docs/superpowers/specs/2026-08-11-building-stats-consumption-design.md`（提交 69b3c82，subagent 审阅修订后获批）

---

### Task 1: composer npz 逐栋数组导出

**Files:**
- Modify: `composer/matrix_writer.py`（_COLUMN_LABELS + write_matrices 签名与主体）
- Modify: `composer/pipeline.py`（_write_matrices + 3 个向量化 helper）
- Test: `tests/composer/test_matrix_writer.py`（追加用例）
- Create: `tests/composer/test_pipeline_thermal_arrays.py`

- [ ] **Step 1: 写失败测试——matrix_writer 三参数可选写入**

追加到 `tests/composer/test_matrix_writer.py`：

```python
    def test_write_thermal_arrays_optional(self):
        """design_heat_load_kW / dhw_avg_load_kW / persons 可选写入 + roundtrip."""
        with tempfile.TemporaryDirectory() as tmp:
            n = 4
            base = dict(
                centroids=np.random.rand(n, 2).astype(np.float32),
                archetype_idx=np.zeros((n, 2), dtype=np.int8),
                floor_area=np.ones(n, dtype=np.float32) * 100.0,
                footprint_area=np.ones(n, dtype=np.float32) * 50.0,
                is_heated=np.ones(n, dtype=bool),
                zone_id=np.zeros(n, dtype=np.int32),
            )
            npz_path, _ = write_matrices(
                tmp, "test_city",
                **base,
                design_heat_load_kW=np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32),
                dhw_avg_load_kW=np.array([0.1, 0.2, 0.3, 0.4], dtype=np.float32),
                persons=np.array([10.0, 20.0, 30.0, 40.0], dtype=np.float32),
            )
            with np.load(npz_path) as data:
                assert "design_heat_load_kW" in data
                assert "dhw_avg_load_kW" in data
                assert "persons" in data
                assert data["persons"].tolist() == [10.0, 20.0, 30.0, 40.0]

    def test_write_thermal_arrays_absent(self):
        """不传热工数组时 npz 不含对应键（旧调用兼容）。"""
        with tempfile.TemporaryDirectory() as tmp:
            n = 2
            npz_path, _ = write_matrices(
                tmp, "test_city",
                centroids=np.zeros((n, 2), dtype=np.float32),
                archetype_idx=np.zeros((n, 2), dtype=np.int8),
                floor_area=np.ones(n, dtype=np.float32),
                footprint_area=np.ones(n, dtype=np.float32),
                is_heated=np.ones(n, dtype=bool),
                zone_id=np.zeros(n, dtype=np.int32),
            )
            with np.load(npz_path) as data:
                assert "design_heat_load_kW" not in data
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/composer/test_matrix_writer.py -q`
Expected: `TypeError: write_matrices() got an unexpected keyword argument 'design_heat_load_kW'`

- [ ] **Step 3: 实现 matrix_writer 扩展**

`composer/matrix_writer.py` 修改三处：

```python
_COLUMN_LABELS: dict[str, list[str]] = {
    ...
    "fraction_along": ["fraction_along"],
    "design_heat_load_kW": ["design_heat_load_kW"],
    "dhw_avg_load_kW": ["dhw_avg_load_kW"],
    "persons": ["persons"],
}
```

```python
def write_matrices(
    out_dir: str,
    city: str,
    *,
    centroids: np.ndarray,
    archetype_idx: np.ndarray,
    floor_area: np.ndarray,
    footprint_area: np.ndarray,
    is_heated: np.ndarray,
    zone_id: np.ndarray,
    demand_node_id: np.ndarray | None = None,
    road_segment_id: np.ndarray | None = None,
    fraction_along: np.ndarray | None = None,
    design_heat_load_kW: np.ndarray | None = None,
    dhw_avg_load_kW: np.ndarray | None = None,
    persons: np.ndarray | None = None,
) -> tuple[Path, Path]:
```

```python
    if fraction_along is not None:
        arrays["fraction_along"] = np.asarray(fraction_along, dtype=np.float32)
    if design_heat_load_kW is not None:
        arrays["design_heat_load_kW"] = np.asarray(design_heat_load_kW, dtype=np.float32)
    if dhw_avg_load_kW is not None:
        arrays["dhw_avg_load_kW"] = np.asarray(dhw_avg_load_kW, dtype=np.float32)
    if persons is not None:
        arrays["persons"] = np.asarray(persons, dtype=np.float32)
```

docstring 的 Returns 前补三个参数说明（dtype float32 [N]）。

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/composer/test_matrix_writer.py -q`
Expected: 全 PASS

- [ ] **Step 5: 写失败测试——_write_matrices 向量化推导 + zone 和自洽**

Create `tests/composer/test_pipeline_thermal_arrays.py`：

```python
"""_write_matrices 逐栋热工数组——与 _compute_building_stats 同口径（zone 和自洽）。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from composer.pipeline import _compute_building_stats, _write_matrices
from composer.matrix_writer import write_matrices


def _buildings_df() -> pd.DataFrame:
    rows = [
        # building_type, era, floor_area, is_heated, zone, persons, dhw_unit, has_dhw
        ("residential", "pre-1980", 1000.0, True, 0, 30.0, 40.0, True),
        ("residential", "post-2015", 2000.0, True, 0, 60.0, 40.0, True),
        ("commercial", "2001-2015", 3000.0, True, 1, 150.0, 20.0, False),
        ("industrial", "pre-1980", 5000.0, False, 1, 0.0, 30.0, True),
        ("public", "1980-2000", 1000.0, True, 1, None, 25.0, True),  # None persons
        ("residential", "unknown-era", 500.0, True, 0, 10.0, 40.0, True),
    ]
    df = pd.DataFrame(
        rows,
        columns=[
            "building_type", "era", "floor_area_m2", "is_heated",
            "zone_id", "persons", "dhw_unit_L_per_person_day", "has_dhw",
        ],
    )
    df["zone_id"] = df["zone_id"].astype(int)
    return df


`_write_matrices` 只写盘不返回数组——测试**直接调用模块级 helper**（Step 6 实现）验证口径，zone 和断言对 helper 输出做：

```python
def test_helpers_zone_sum_match_stats():
    from composer.pipeline import (
        _building_design_heat_load_kW,
        _building_dhw_avg_load_kW,
        _building_persons,
    )

    buildings = _buildings_df()
    stats = _compute_building_stats(buildings, climate_zone="north")
    design = _building_design_heat_load_kW(buildings)
    dhw = _building_dhw_avg_load_kW(buildings)
    persons = _building_persons(buildings)

    zids = sorted(set(buildings["zone_id"]))
    for z in zids:
        mask = buildings["zone_id"].to_numpy() == z
        key = f"zone_{z}"
        assert np.isclose(
            float(np.sum(design[mask])), stats["design_heat_load_kW"][key],
            rtol=1e-4, atol=0.05,
        ), f"design zone {z}"
        assert np.isclose(
            float(np.sum(dhw[mask])), stats["dhw_avg_load_kW"][key],
            rtol=1e-4, atol=0.05,
        ), f"dhw zone {z}"
        assert np.isclose(
            float(np.sum(persons[mask])), stats["persons"][key],
            rtol=1e-4, atol=0.05,
        ), f"persons zone {z}"


def test_unheated_zero_and_nan_filled():
    from composer.pipeline import (
        _building_design_heat_load_kW,
        _building_dhw_avg_load_kW,
        _building_persons,
    )

    buildings = _buildings_df()
    design = _building_design_heat_load_kW(buildings)
    dhw = _building_dhw_avg_load_kW(buildings)
    persons = _building_persons(buildings)

    unheated = buildings["is_heated"].to_numpy() == False  # noqa: E712
    assert np.all(design[unheated] == 0.0)
    assert np.all(dhw[unheated] == 0.0)
    assert np.all(persons[unheated] == 0.0)
    assert not np.isnan(persons).any()  # None persons → 0
    # 无 has_dhw 的商业楼 dhw = 0（即便 heated）
    commercial_mask = (buildings["building_type"] == "commercial").to_numpy()
    assert np.all(dhw[commercial_mask] == 0.0)
```

- [ ] **Step 6: 跑测试确认失败**

Run: `uv run pytest tests/composer/test_pipeline_thermal_arrays.py -q`
Expected: `ImportError: cannot import name '_building_design_heat_load_kW'`

- [ ] **Step 7: 实现 pipeline helper + _write_matrices 接线**

`composer/pipeline.py` 在 `_compute_building_stats` 之后加 3 个模块级函数与常量：

```python
_DHW_TR_C = 60.0
_DHW_TL_WINTER_C = 5.0
_DHW_T_H = 24.0


def _qf_lookup_table() -> dict[tuple[str, str], float]:
    """qf 查表（type, 节能等级）→ W/m²——与 _compute_building_stats 同源。"""
    from composer.constants import ERA_TO_ENERGY_LEVEL, QF_BY_TYPE_W_PER_M2

    return {
        (bt, lvl): QF_BY_TYPE_W_PER_M2[bt][lvl]
        for bt in QF_BY_TYPE_W_PER_M2
        for lvl in ("no_retrofit", "step2", "step3")
    }


def _building_design_heat_load_kW(buildings: pd.DataFrame) -> np.ndarray:
    """逐栋设计热负荷 [kW]——qf(附录6-1) × 面积 / 1000，非 heated 为 0。"""
    from composer.constants import ERA_TO_ENERGY_LEVEL

    lookup = _qf_lookup_table()
    levels = (
        buildings["era"].map(ERA_TO_ENERGY_LEVEL).fillna("no_retrofit").astype(str)
    )
    qf_arr = np.array(
        [
            lookup[(bt, lvl)]
            for bt, lvl in zip(
                buildings["building_type"].astype(str), levels, strict=True
            )
        ],
        dtype=float,
    )
    load = qf_arr * buildings["floor_area_m2"].to_numpy(dtype=float) / 1000.0
    load[~buildings["is_heated"].to_numpy(dtype=bool)] = 0.0
    return load.astype(np.float32)


def _building_dhw_avg_load_kW(buildings: pd.DataFrame) -> np.ndarray:
    """逐栋 DHW 平均负荷 [kW]——0.001163·persons·unit·(tr−tl)/T，heated 且 has_dhw。"""
    persons = np.nan_to_num(buildings["persons"].to_numpy(dtype=float), nan=0.0)
    unit = np.nan_to_num(
        buildings["dhw_unit_L_per_person_day"].to_numpy(dtype=float), nan=0.0
    )
    heated = buildings["is_heated"].to_numpy(dtype=bool)
    has_dhw = buildings["has_dhw"].fillna(False).to_numpy(dtype=bool)
    load = np.zeros(len(buildings), dtype=float)
    mask = heated & has_dhw
    load[mask] = (
        0.001163 * persons[mask] * unit[mask]
        * (_DHW_TR_C - _DHW_TL_WINTER_C)
        / _DHW_T_H
    )
    return load.astype(np.float32)


def _building_persons(buildings: pd.DataFrame) -> np.ndarray:
    """逐栋人数——NaN → 0，非 heated 为 0（与 stats heated-only 口径一致）。"""
    persons = np.nan_to_num(buildings["persons"].to_numpy(dtype=float), nan=0.0)
    persons[~buildings["is_heated"].to_numpy(dtype=bool)] = 0.0
    return persons.astype(np.float32)
```

`_write_matrices` 的 `write_matrices(...)` 调用前追加：

```python
    design_heat_load_kW = _building_design_heat_load_kW(buildings)
    dhw_avg_load_kW = _building_dhw_avg_load_kW(buildings)
    persons = _building_persons(buildings)
```

并给 `write_matrices(...)` 调用增加三个命名参数：

```python
    write_matrices(
        out_dir, city,
        centroids=centroids,
        archetype_idx=archetype_idx,
        floor_area=floor_area,
        footprint_area=footprint_area,
        is_heated=is_heated,
        zone_id=zone_id,
        demand_node_id=demand_node_id,
        road_segment_id=road_segment_id,
        fraction_along=fraction_along,
        design_heat_load_kW=design_heat_load_kW,
        dhw_avg_load_kW=dhw_avg_load_kW,
        persons=persons,
    )
```

- [ ] **Step 8: 跑测试确认通过**

Run: `uv run pytest tests/composer/ -q`
Expected: 全部 PASS（既有 + 新增）

- [ ] **Step 9: 提交**

```bash
git add composer/matrix_writer.py composer/pipeline.py tests/composer/
git commit -m "feat(composer): npz 逐栋热工数组（design_heat_load_kW/dhw_avg_load_kW/persons）——与 building_stats 同口径 zone 自洽"
```

---

### Task 2: forge ComposeOutput OPTIONAL 声明

**Files:**
- Modify: `thermanexus/forge/compose_output.py`
- Create: `tests/test_forge/test_compose_output.py`

- [ ] **Step 1: 写失败测试**

Create `tests/test_forge/test_compose_output.py`：

```python
"""ComposeOutput 加载 npz 热工数组——OPTIONAL 键，旧 npz 兼容。"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np

from composer.matrix_writer import write_matrices
from thermanexus.forge.compose_output import ComposeOutput


def _write_npz(tmp: Path, *, with_thermal: bool) -> Path:
    n = 3
    base = dict(
        centroids=np.random.rand(n, 2).astype(np.float32),
        archetype_idx=np.zeros((n, 2), dtype=np.int8),
        floor_area=np.ones(n, dtype=np.float32) * 100.0,
        footprint_area=np.ones(n, dtype=np.float32) * 50.0,
        is_heated=np.ones(n, dtype=bool),
        zone_id=np.zeros(n, dtype=np.int32),
    )
    if with_thermal:
        base.update(
            design_heat_load_kW=np.array([1.0, 2.0, 3.0], dtype=np.float32),
            dhw_avg_load_kW=np.array([0.1, 0.2, 0.3], dtype=np.float32),
            persons=np.array([10.0, 20.0, 30.0], dtype=np.float32),
        )
    city_dir = tmp / "test_city"
    city_dir.mkdir(parents=True, exist_ok=True)
    write_matrices(str(tmp), "test_city", **base)
    (city_dir / "test_city_meta.json").write_text('{"city": "test_city"}', encoding="utf-8")
    return city_dir


def test_loads_thermal_arrays_when_present():
    with tempfile.TemporaryDirectory() as tmp:
        city_dir = _write_npz(Path(tmp), with_thermal=True)
        co = ComposeOutput.from_directory("test_city", city_dir)
        assert co.design_heat_load_kW is not None
        assert co.dhw_avg_load_kW is not None
        assert co.persons is not None
        assert co.persons.tolist() == [10.0, 20.0, 30.0]


def test_thermal_arrays_none_when_absent():
    with tempfile.TemporaryDirectory() as tmp:
        city_dir = _write_npz(Path(tmp), with_thermal=False)
        co = ComposeOutput.from_directory("test_city", city_dir)
        assert co.design_heat_load_kW is None
        assert co.dhw_avg_load_kW is None
        assert co.persons is None
```

**注意**：ComposeOutput.from_directory 还会读 gpkg（`_load_pipe_candidates(gpkg_path)`）与 buildings（`_load_matrices(city_dir)`）——测试需最小 gpkg。若 gpkg 缺失导致加载失败，测试改为**直接调用 `_extract_optional` + `_load_npz`**（下述 Step 3 的加载单元），避免 gpkg 依赖：

```python
def test_extract_optional_thermal_keys():
    from thermanexus.forge.compose_output import ComposeOutput

    data = {
        "demand_node_id": np.array([1, 2], dtype=np.int32),
        "design_heat_load_kW": np.array([1.0, 2.0], dtype=np.float32),
        "dhw_avg_load_kW": np.array([0.1, 0.2], dtype=np.float32),
        "persons": np.array([10.0, 20.0], dtype=np.float32),
    }
    opt = ComposeOutput._extract_optional(data)
    assert opt["design_heat_load_kW"].tolist() == [1.0, 2.0]
    assert opt["dhw_avg_load_kW"].tolist() == [0.1, 0.2]
    assert opt["persons"].tolist() == [10.0, 20.0]

    missing = ComposeOutput._extract_optional({})
    assert missing["design_heat_load_kW"] is None
    assert missing["dhw_avg_load_kW"] is None
    assert missing["persons"] is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_forge/test_compose_output.py -q`
Expected: `AttributeError: 'dict' object has no attribute 'design_heat_load_kW'` 或 KeyError

- [ ] **Step 3: 实现 ComposeOutput 扩展**

`thermanexus/forge/compose_output.py` 三处：

```python
OPTIONAL_NPZ_KEYS = frozenset({
    "demand_node_id",
    "road_segment_id",
    "fraction_along",
    "design_heat_load_kW",
    "dhw_avg_load_kW",
    "persons",
})
```

dataclass 字段（紧跟 `fraction_along` 之后）：

```python
    # 逐栋热工数组（0.1.43+，OPTIONAL——旧 npz 无此键时为 None）
    design_heat_load_kW: np.ndarray | None = None   # [N] float32 — qf 设计热负荷 [kW]
    dhw_avg_load_kW: np.ndarray | None = None       # [N] float32 — DHW 平均负荷 [kW]
    persons: np.ndarray | None = None               # [N] float32 — 人数（heated）
```

`_extract_optional` 返回值追加：

```python
        return {
            "demand_node_id": data.get("demand_node_id"),
            "road_segment_id": data.get("road_segment_id"),
            "fraction_along": data.get("fraction_along"),
            "design_heat_load_kW": data.get("design_heat_load_kW"),
            "dhw_avg_load_kW": data.get("dhw_avg_load_kW"),
            "persons": data.get("persons"),
        }
```

`from_directory` 的构造调用追加：

```python
            demand_node_id=optional.get("demand_node_id"),
            road_segment_id=optional.get("road_segment_id"),
            fraction_along=optional.get("fraction_along"),
            design_heat_load_kW=optional.get("design_heat_load_kW"),
            dhw_avg_load_kW=optional.get("dhw_avg_load_kW"),
            persons=optional.get("persons"),
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_forge/test_compose_output.py -q`
Expected: PASS。随后跑 forge 既有测试确认无回归：
`uv run pytest tests/test_forge/ -q`

- [ ] **Step 5: 提交**

```bash
git add thermanexus/forge/compose_output.py tests/test_forge/test_compose_output.py
git commit -m "feat(forge): ComposeOutput 声明 npz 逐栋热工数组（OPTIONAL，旧 npz 兼容）"
```

---

### Task 3: 按类型需求曲线（demand.py 新增函数）

**Files:**
- Modify: `thermanexus/data/demand.py`
- Test: `tests/test_demand.py`（追加用例）

- [ ] **Step 1: 写失败测试**

追加到 `tests/test_demand.py`：

```python
def test_generate_type_demand_profiles_sums_to_aggregate():
    """按类型曲线跨类型求和 == generate_demand_profiles 聚合曲线（同参数）。"""
    import numpy as np
    from contracts import BuildingArchetypeRef, ZoneConfig
    from thermanexus.data.demand import (
        generate_demand_profiles,
        generate_type_demand_profiles,
    )

    T = 48
    T_out = np.linspace(-5.0, 5.0, T)
    I_solar = np.zeros(T)
    zones = [
        ZoneConfig(
            id="z1", name="Z1",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="residential_heavy", count=2, total_floor_area_m2=2000.0
                ),
                BuildingArchetypeRef(
                    type="commercial", count=1, total_floor_area_m2=1000.0
                ),
            ],
        ),
        ZoneConfig(
            id="z2", name="Z2",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="residential_light", count=3, total_floor_area_m2=1500.0
                ),
            ],
        ),
    ]

    full = generate_demand_profiles(zones, T_out, I_solar)
    full_curve = np.zeros(T)
    for (t, _z), v in full.items():
        full_curve[t] += v

    curves = generate_type_demand_profiles(zones, T_out, I_solar)
    assert set(curves.keys()) == {"residential_heavy", "residential_light", "commercial"}
    total = np.zeros(T)
    for c in curves.values():
        total += c
    np.testing.assert_allclose(total, full_curve, rtol=1e-12)
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_demand.py::test_generate_type_demand_profiles_sums_to_aggregate -q`
Expected: `ImportError: cannot import name 'generate_type_demand_profiles'`

- [ ] **Step 3: 实现 generate_type_demand_profiles**

`thermanexus/data/demand.py` 末尾（`generate_demand_profiles` 之后）新增：

```python
def generate_type_demand_profiles(
    zones: list[ZoneConfig],
    T_out: np.ndarray,
    I_solar: np.ndarray,
    **kwargs: Any,
) -> dict[str, np.ndarray]:
    """按建筑类型聚合的逐时需求曲线（跨 zone 汇总，键为 ARCHETYPES 键）。

    复用 :func:`generate_demand_profiles`——对每个类型构造仅含该类型
    archetype 引用的 zone 副本（Pydantic ``model_copy``），分类型调用后
    跨 zone 累加。总计算量与一次全量调用相同；不改动
    ``generate_demand_profiles`` 本体（位级兼容零风险）。

    返回 ``{archetype_type: [T] 需求 kW}``——键为 ``ARCHETYPES`` 键
    （residential_heavy/residential_light/commercial/industrial/
    southern_residential/southern_commercial），与 composer 四类型的
    映射由调用方负责（见 analysis/building_load_validation 与报告脚本）。

    Parameters
    ----------
    zones : list[ZoneConfig]
        同 ``generate_demand_profiles``。
    T_out, I_solar : np.ndarray
        同 ``generate_demand_profiles``。
    **kwargs : Any
        透传给 ``generate_demand_profiles``（T_indoor/southern_setback/
        use_schedule/cooling_mode 等）。
    """
    types = sorted({ref.type for z in zones for ref in z.building_archetypes})
    curves: dict[str, np.ndarray] = {}
    for t in types:
        sub_zones = [
            z.model_copy(
                update={
                    "building_archetypes": [
                        r for r in z.building_archetypes if r.type == t
                    ]
                }
            )
            for z in zones
        ]
        res = generate_demand_profiles(sub_zones, T_out, I_solar, **kwargs)
        curve = np.zeros(len(T_out), dtype=float)
        for (idx, _zid), v in res.items():
            curve[idx] += v
        curves[t] = curve
    return curves
```

确认 `demand.py` 顶部已 import `Any`（无则补 `from typing import Any`）。

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_demand.py -q`
Expected: 全部 PASS（既有 + 新增）

- [ ] **Step 5: 提交**

```bash
git add thermanexus/data/demand.py tests/test_demand.py
git commit -m "feat(demand): generate_type_demand_profiles——按建筑类型聚合需求曲线（复用既有函数，零位级风险）"
```

---

### Task 4: analysis 跨源校验纯函数

**Files:**
- Create: `thermanexus/analysis/building_load_validation.py`
- Create: `tests/test_building_load_validation.py`

- [ ] **Step 1: 写失败测试**

Create `tests/test_building_load_validation.py`：

```python
"""analysis/building_load_validation——qf 静态 vs 物理动态跨源校验（纯函数）。"""

from __future__ import annotations

import numpy as np

from thermanexus.analysis.building_load_validation import (
    compare_zone_design_vs_demand,
    summarize_city,
)


def test_zone_comparison_known_values():
    design = {"z1": 100.0, "z2": 50.0}
    peak = {"z1": 80.0, "z2": 100.0}
    out = compare_zone_design_vs_demand(design, peak, ["z1", "z2"])
    assert out[0] == {
        "zone_id": "z1",
        "design_heat_load_kW": 100.0,
        "physics_peak_kW": 80.0,
        "ratio_static_over_dynamic": 1.25,
        "deviation_pct": 25.0,
    }
    assert out[1]["ratio_static_over_dynamic"] == 0.5
    assert out[1]["deviation_pct"] == -50.0


def test_zone_comparison_zero_peak_is_nan():
    design = {"z1": 10.0}
    out = compare_zone_design_vs_demand(design, {"z1": 0.0}, ["z1"])
    assert np.isnan(out[0]["ratio_static_over_dynamic"])


def test_city_summary():
    design = {"z1": 100.0, "z2": 50.0}
    peak = {"z1": 80.0, "z2": 100.0}
    zone = compare_zone_design_vs_demand(design, peak, ["z1", "z2"])
    summary = summarize_city(
        zone_comparisons=zone,
        total_design_kW=150.0,
        total_peak_kW=180.0,
        heated_floor_area_m2=10_000_000.0,
        zone_consistency_dev_pct={"z1": 0.0, "z2": 0.0},
    )
    assert summary["design_heat_load_kW"] == 150.0
    assert summary["density_W_per_m2"] == 15.0
    assert np.isclose(summary["ratio_static_over_dynamic"], 150.0 / 180.0)
    assert summary["zone_consistency_max_dev_pct"] == 0.0
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_building_load_validation.py -q`
Expected: `ModuleNotFoundError: No module named 'thermanexus.analysis.building_load_validation'`

- [ ] **Step 3: 实现 analysis 模块**

Create `thermanexus/analysis/building_load_validation.py`：

```python
"""跨源负荷校验——qf 静态设计负荷 vs 1R1C 物理需求（纯函数）。

依赖规则：analysis/ 仅依赖 config/——本模块零 pyomo、零 composer 引用；
所有数据（统计、曲线、区间、映射）由调用方（脚本层）传入。

口径注记（报告 caveats 引用）：
- design_heat_load_kW 为附录 6-1 静态指标（Σ area×qf，含 5% 管网损失）；
  physics_peak_kW 为天气驱动 1R1C 全季峰值——两者定义不同，比值是
  "静态规划 vs 动态仿真"的方法学证据，非误差诊断。
- physics_peak_qf 分母为 heated-only 面积（与静态侧一致）。
"""

from __future__ import annotations

from typing import Any

import numpy as np


def compare_zone_design_vs_demand(
    design_heat_load_kW: dict[str, float],
    peak_demand_kW: dict[str, float],
    zone_ids: list[str],
) -> list[dict[str, Any]]:
    """逐 zone 对比 qf 静态设计负荷与物理需求峰值。

    Parameters
    ----------
    design_heat_load_kW : dict[str, float]
        逐 zone 设计热负荷 [kW]（键 = 场景 zone id）。
    peak_demand_kW : dict[str, float]
        逐 zone 全季物理需求峰值 [kW]。
    zone_ids : list[str]
        参与对比的 zone id 列表（键对齐由调用方保证）。

    Returns
    -------
    list[dict]
        每项含 zone_id / design_heat_load_kW / physics_peak_kW /
        ratio_static_over_dynamic（design/peak，peak=0 时 NaN）/
        deviation_pct（(ratio−1)×100，一位小数）。
    """
    out: list[dict[str, Any]] = []
    for zid in zone_ids:
        design = design_heat_load_kW.get(zid, 0.0)
        peak = peak_demand_kW.get(zid, 0.0)
        ratio = design / peak if peak > 0 else float("nan")
        out.append(
            {
                "zone_id": zid,
                "design_heat_load_kW": round(design, 2),
                "physics_peak_kW": round(peak, 2),
                "ratio_static_over_dynamic": round(ratio, 3),
                "deviation_pct": round((ratio - 1.0) * 100.0, 1),
            }
        )
    return out


def compare_type_loads(
    area_weighted_qf_W_per_m2: dict[str, float],
    type_curves_kW: dict[str, np.ndarray],
    heated_floor_area_m2: dict[str, float],
    archetype_to_building_type: dict[str, str],
    interval_W_per_m2: dict[str, tuple[float, float]],
) -> list[dict[str, Any]]:
    """按 building_type 聚合：静态加权 qf vs 类型动态峰值 qf。

    动态峰值密度 = max(类型曲线) × 1000 / heated 面积（双侧 heated-only）。
    类型曲线键为 ARCHETYPES 键，经 ``archetype_to_building_type`` 归并；
    无映射的类型按原键保留。public 无独立物理原型（映射到 commercial）
    的注记由调用方写入 caveats。
    """
    agg_curve: dict[str, np.ndarray] = {}
    for archetype, curve in type_curves_kW.items():
        bt = archetype_to_building_type.get(archetype, archetype)
        agg_curve.setdefault(bt, np.zeros_like(curve, dtype=float))
        agg_curve[bt] += curve

    out: list[dict[str, Any]] = []
    for bt, curve in sorted(agg_curve.items()):
        peak_kw = float(np.max(curve)) if curve.size else 0.0
        peak_hour = int(np.argmax(curve) % 24) if curve.size else 0
        area = heated_floor_area_m2.get(bt, 0.0)
        peak_qf = peak_kw * 1000.0 / area if area > 0 else float("nan")
        interval = interval_W_per_m2.get(bt)
        in_interval = (
            interval[0] <= peak_qf <= interval[1]
            if interval is not None and not np.isnan(peak_qf)
            else None
        )
        out.append(
            {
                "building_type": bt,
                "area_weighted_qf_W_per_m2": round(area_weighted_qf_W_per_m2.get(bt, 0.0), 2),
                "physics_peak_qf_W_per_m2": round(peak_qf, 2),
                "peak_hour": peak_hour,
                "interval_W_per_m2": list(interval) if interval else None,
                "in_interval": in_interval,
            }
        )
    return out


def summarize_city(
    zone_comparisons: list[dict[str, Any]],
    total_design_kW: float,
    total_peak_kW: float,
    heated_floor_area_m2: float,
    zone_consistency_dev_pct: dict[str, float],
) -> dict[str, Any]:
    """城市级汇总——密度 W/m²（heated-only）、静态/动态比值、zone 自洽最大偏差。"""
    density = total_design_kW * 1000.0 / heated_floor_area_m2 if heated_floor_area_m2 > 0 else float("nan")
    max_dev = max(zone_consistency_dev_pct.values()) if zone_consistency_dev_pct else 0.0
    return {
        "design_heat_load_kW": round(total_design_kW, 2),
        "physics_peak_kW": round(total_peak_kW, 2),
        "density_W_per_m2": round(density, 2),
        "ratio_static_over_dynamic": round(total_design_kW / total_peak_kW, 3) if total_peak_kW > 0 else None,
        "zone_consistency_max_dev_pct": round(max_dev, 4),
        "n_zones": len(zone_comparisons),
    }


def render_markdown(report: dict[str, Any]) -> str:
    """报告 dict → markdown 文本（脚本层落盘用）。"""
    lines: list[str] = []
    lines.append(f"# {report['city']} 跨源负荷校验报告（qf 静态 vs 1R1C 物理）")
    lines.append("")
    lines.append(f"- 生成时间：{report.get('generated_at', '')}")
    lines.append(f"- zone 数：{report['summary']['n_zones']}")
    lines.append(
        f"- 城市密度：{report['summary']['density_W_per_m2']} W/m²"
        f"（附录 6-1 混合档 [30, 67]）"
    )
    lines.append(
        f"- 静态/动态峰值比：{report['summary']['ratio_static_over_dynamic']}"
    )
    lines.append("")
    lines.append("## zone 级对比")
    lines.append("")
    lines.append("| zone | 设计负荷 kW | 物理峰值 kW | 比值 | 偏差 % |")
    lines.append("|---|---|---|---|---|")
    for z in report["zone_comparison"]:
        lines.append(
            f"| {z['zone_id']} | {z['design_heat_load_kW']} | "
            f"{z['physics_peak_kW']} | {z['ratio_static_over_dynamic']} | "
            f"{z['deviation_pct']} |"
        )
    lines.append("")
    lines.append("## 类型级对比（附录 6-1 区间判据）")
    lines.append("")
    lines.append("| 类型 | 静态加权 qf W/m² | 动态峰值 qf W/m² | 峰值小时 | 区间 | 落区间 |")
    lines.append("|---|---|---|---|---|---|")
    for t in report["type_comparison"]:
        iv = t["interval_W_per_m2"]
        lines.append(
            f"| {t['building_type']} | {t['area_weighted_qf_W_per_m2']} | "
            f"{t['physics_peak_qf_W_per_m2']} | {t['peak_hour']} | "
            f"{iv[0] if iv else '-'}–{iv[1] if iv else '-'} | "
            f"{t['in_interval']} |"
        )
    lines.append("")
    lines.append("## 口径注记（caveats）")
    lines.append("")
    for c in report.get("caveats", []):
        lines.append(f"- {c}")
    lines.append("")
    return "\n".join(lines)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_building_load_validation.py -q`
Expected: 全 PASS

- [ ] **Step 5: 提交**

```bash
git add thermanexus/analysis/building_load_validation.py tests/test_building_load_validation.py
git commit -m "feat(analysis): 跨源负荷校验纯函数（zone/type 对比 + 城市汇总 + markdown 渲染）"
```

---

### Task 5: 脚本（regen_npz + 校验报告）

**Files:**
- Create: `scripts/regen_npz.py`
- Create: `scripts/building_load_validation.py`
- 依赖：Task 1-4 的产物（scripts 层 excluded from mypy/pytest，人工验证）

- [ ] **Step 1: 创建 regen_npz.py**

Create `scripts/regen_npz.py`：

```python
"""npz 增量重生成——gpkg → .npz（含逐栋热工数组），分钟级。

背景：npz 新数组落盘后，既有 compose 产物的 .npz 缺新键；全量
``compose --force`` 1.5h/城（OPTICS 瓶颈），本脚本仅重写 npz 与
_columns.json，不动 gpkg/meta。

用法::

    PYTHONPATH=. uv run python scripts/regen_npz.py 西安
    PYTHONPATH=. uv run python scripts/regen_npz.py --all
"""

import argparse
import sys
from pathlib import Path

import geopandas as gpd

from composer.pipeline import _write_matrices


def regen(city: str, out_dir: str) -> None:
    gpkg_path = Path(out_dir) / city / f"{city}.gpkg"
    if not gpkg_path.exists():
        raise FileNotFoundError(f"gpkg 不存在: {gpkg_path}")
    buildings = gpd.read_file(gpkg_path)
    _write_matrices(out_dir, city, buildings)
    print(f"[regen-npz] {city}: {len(buildings)} buildings -> npz rewritten")


def main() -> int:
    parser = argparse.ArgumentParser(description="重写城市 npz（gpkg → npz）")
    parser.add_argument("city", nargs="?", help="城市名（中文）")
    parser.add_argument("--all", action="store_true", help="全部已 compose 城市")
    parser.add_argument("--out-dir", default="data/composed/city", help="composer 输出根目录")
    args = parser.parse_args()

    if args.all:
        for p in sorted(Path(args.out_dir).iterdir()):
            if p.is_dir() and (p / f"{p.name}.gpkg").exists():
                regen(p.name, args.out_dir)
    elif args.city:
        regen(args.city, args.out_dir)
    else:
        parser.error("需要 city 参数或 --all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: 冒烟验证 regen_npz**

Run: `PYTHONPATH=. uv run python scripts/regen_npz.py --help`
Expected: 帮助输出正常。

（真实数据验证放在 Task 6 集成——等 job 3734 完成后。）

- [ ] **Step 3: 创建 building_load_validation.py**

Create `scripts/building_load_validation.py`：

```python
"""building_stats 消费一期——跨源负荷校验报告（qf 静态 vs 1R1C 物理）。

流程：composer 输出 → 重建场景（当前 compose 口径 + zone 断言）→
全季需求生成（load_weather + generate_demand_profiles）→ 按类型曲线
（generate_type_demand_profiles）→ analysis 纯函数 → markdown/JSON/图。

zone 对齐硬约束：场景 zone 集合必须与 npz/meta 一致，否则 raise——
不得复用旧 zone 数场景（如 xian-54-001 与新 14-zone 产物不匹配）。

用法::

    PYTHONPATH=. uv run python scripts/building_load_validation.py 西安
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from composer.pipeline import _compute_building_stats
from contracts.scenario import scenario_to_config
from thermanexus.analysis.building_load_validation import (
    compare_type_loads,
    compare_zone_design_vs_demand,
    render_markdown,
    summarize_city,
)
from thermanexus.data.demand import generate_demand_profiles, generate_type_demand_profiles
from thermanexus.data.station_registry import station_to_latlon
from thermanexus.data.weather import load_weather
from thermanexus.forge.compose_output import ComposeOutput
from thermanexus.forge.scenario_builder import MultiZoneBuilder, build_scenario_from_composer

# 城市名罗马化映射（CLI 支持中文/罗马化）
CITY_ALIASES = {
    "xian": "西安", "shenyang": "沈阳", "jinan": "济南", "wuhai": "乌海",
    "jiuquan": "酒泉", "wuhan": "武汉", "chengdu": "成都",
}

# ARCHETYPES 键 → composer 四类型（public 无独立原型——forge 映射到
# commercial，口径注记见 caveats）
ARCHETYPE_TO_BUILDING_TYPE = {
    "residential_heavy": "residential",
    "residential_light": "residential",
    "southern_residential": "residential",
    "commercial": "commercial",
    "southern_commercial": "commercial",
    "industrial": "industrial",
}

# 附录 6-1 类型区间（W/m²，来源 docs/2026-08-10-xian-recompose-benchmark.md §3）
TYPE_INTERVAL_W_PER_M2 = {
    "residential": (30.0, 64.0),
    "commercial": (45.0, 75.0),
    "public": (45.0, 75.0),
    "industrial": (40.0, 70.0),
}

YEAR = 2023
OUT_REPORT = "docs/2026-08-11-{city}-building-load-validation.md"
OUT_JSON = "data/derived/building-load-validation-{city}.json"
OUT_FIG_PREFIX = "docs/deliverables/figures/building-load-{city}"


def resolve_city(arg: str) -> str:
    return CITY_ALIASES.get(arg.lower(), arg)


def zone_id_of(building_stats: dict) -> list[str]:
    """meta building_stats 的 zone 键（zone_<id>）→ 场景 zone id 列表。"""
    keys = sorted(building_stats["design_heat_load_kW"], key=lambda k: int(k.split("_", 1)[1]))
    return [k.split("_", 1)[1] for k in keys]


def main() -> int:
    parser = argparse.ArgumentParser(description="跨源负荷校验报告")
    parser.add_argument("city", help="城市名（中文或罗马化，如 西安/xian）")
    parser.add_argument("--out-dir", default="data/composed/city", help="composer 输出根目录")
    args = parser.parse_args()

    city = resolve_city(args.city)
    t0 = time.perf_counter()

    # 1. composer 输出
    co = ComposeOutput.from_directory(city, Path(args.out_dir) / city)
    meta = co.meta
    building_stats = meta.get("building_stats")
    if not building_stats:
        raise ValueError(f"{city}: meta 无 building_stats 块——需 0.1.43+ 重 compose")
    if co.design_heat_load_kW is None or co.dhw_avg_load_kW is None or co.persons is None:
        raise ValueError(f"{city}: npz 缺热工数组——先跑 scripts/regen_npz.py {city}")

    # 2. 场景重建（当前 compose 口径）+ zone 对齐断言
    scenario = build_scenario_from_composer(city, builder=MultiZoneBuilder, city_dir=Path(args.out_dir) / city)
    config = scenario_to_config(scenario)
    scenario_zone_ids = [z.id for z in config.spatial.zones]
    meta_zone_ids = zone_id_of(building_stats)
    if sorted(scenario_zone_ids) != sorted(meta_zone_ids):
        raise ValueError(
            f"zone 对齐失败: 场景 {len(scenario_zone_ids)} vs meta {len(meta_zone_ids)}"
            f"——必须基于当前 compose 输出重建场景"
        )

    # 3. npz zone 和 vs meta building_stats 自洽断言（失败即 raise）
    design = np.asarray(co.design_heat_load_kW, dtype=np.float64)
    dhw = np.asarray(co.dhw_avg_load_kW, dtype=np.float64)
    persons = np.asarray(co.persons, dtype=np.float64)
    heated = np.asarray(co.is_heated, dtype=bool)
    zids_npz = np.asarray(co.zone_id, dtype=np.int32)
    zone_consistency_dev: dict[str, float] = {}
    for zid in meta_zone_ids:
        mask = zids_npz == int(zid)
        key = f"zone_{zid}"
        for arr, stats_key in ((design, "design_heat_load_kW"), (dhw, "dhw_avg_load_kW")):
            s = float(np.sum(arr[mask]))
            ref = float(building_stats[stats_key][key])
            dev = (s - ref) / ref if ref != 0 else 0.0
            if abs(dev) > 1e-4 and abs(s - ref) > 0.05:
                raise ValueError(
                    f"{city} zone {zid} {stats_key} 自洽失败: npz={s:.3f} meta={ref:.3f}"
                )
        p = float(np.sum(persons[mask]))
        ref_p = float(building_stats["persons"][key])
        zone_consistency_dev[zid] = (p - ref_p) / ref_p if ref_p != 0 else 0.0

    # 4. 全季需求（直调两级：weather → demand，不走 LP 管线）
    lat, lon = station_to_latlon(config.meta.station_id)
    weather = load_weather(
        lat=lat, lon=lon, year=YEAR,
        season_start=config.temporal.heating_season.start,
        season_end=config.temporal.heating_season.end,
    )
    demand_dict = generate_demand_profiles(
        zones=config.spatial.zones,
        T_out=weather.T_out,
        I_solar=weather.GHI,
        T_indoor=config.comfort.T_max,
        southern_setback=config.comfort.southern_setback,
    )
    peak_kw: dict[str, float] = {}
    for zid in scenario_zone_ids:
        peak_kw[zid] = max(
            (v for (t, z), v in demand_dict.items() if z == zid), default=0.0
        )

    # 5. 按类型曲线
    type_curves = generate_type_demand_profiles(
        zones=config.spatial.zones,
        T_out=weather.T_out,
        I_solar=weather.GHI,
        T_indoor=config.comfort.T_max,
        southern_setback=config.comfort.southern_setback,
    )

    # 6. 逐类型静态量（gpkg 读列——npz 无类型字符串列；设计负荷用 qf 表重算，
    #    gpkg 无 design_heat_load_kW 列；scripts 层 import composer.constants 合法）
    import geopandas as gpd

    gpkg = gpd.read_file(f"{args.out_dir}/{city}/{city}.gpkg")
    from composer.constants import ERA_TO_ENERGY_LEVEL, QF_BY_TYPE_W_PER_M2

    qf_lookup = {
        (bt, lvl): QF_BY_TYPE_W_PER_M2[bt][lvl]
        for bt in QF_BY_TYPE_W_PER_M2
        for lvl in ("no_retrofit", "step2", "step3")
    }
    type_area: dict[str, float] = {}
    type_qf: dict[str, float] = {}
    heated_g = gpkg[gpkg["is_heated"]]
    for bt, grp in heated_g.groupby("building_type"):
        levels = grp["era"].map(ERA_TO_ENERGY_LEVEL).fillna("no_retrofit").astype(str)
        area = float(grp["floor_area_m2"].sum())
        load_kw = sum(
            qf_lookup[(b, l)] * f / 1000.0
            for b, l, f in zip(
                grp["building_type"].astype(str), levels, grp["floor_area_m2"], strict=True
            )
        )
        type_area[bt] = area
        type_qf[bt] = load_kw * 1000.0 / area if area > 0 else 0.0

    # 7. analysis 纯函数
    zone_comparison = compare_zone_design_vs_demand(
        {z: float(building_stats["design_heat_load_kW"][f"zone_{z}"]) for z in meta_zone_ids},
        peak_kw,
        meta_zone_ids,
    )
    type_comparison = compare_type_loads(
        area_weighted_qf_W_per_m2=type_qf,
        type_curves_kW=type_curves,
        heated_floor_area_m2=type_area,
        archetype_to_building_type=ARCHETYPE_TO_BUILDING_TYPE,
        interval_W_per_m2=TYPE_INTERVAL_W_PER_M2,
    )
    summary = summarize_city(
        zone_comparisons=zone_comparison,
        total_design_kW=sum(float(building_stats["design_heat_load_kW"][f"zone_{z}"]) for z in meta_zone_ids),
        total_peak_kW=sum(peak_kw.values()),
        heated_floor_area_m2=sum(
            float(building_stats["heated_floor_area_m2"][f"zone_{z}"]) for z in meta_zone_ids
        ),
        zone_consistency_dev_pct=zone_consistency_dev,
    )
    report = {
        "city": city,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "zone_comparison": zone_comparison,
        "type_comparison": type_comparison,
        "summary": summary,
        "caveats": [
            "design_heat_load_kW 为附录 6-1 静态指标（Σ area×qf，含 5% 管网损失）；"
            "physics_peak_kW 为天气驱动 1R1C 全季峰值——比值是静态规划 vs 动态仿真的"
            "方法学证据，非误差诊断（讲座：不能按最高负荷直接取值）",
            "physics_peak_qf 分母为 heated-only 面积（双侧一致）",
            "public 无独立物理原型（forge 映射到 commercial 原型）——静态侧独立统计，"
            "动态侧并入 commercial",
            "zone 自洽判据：npz 求和 vs meta ≤ 0.01% + 0.05 kW（本报告已断言通过）",
        ],
    }

    # 8. 落盘：markdown + JSON
    Path(OUT_REPORT.format(city=city)).parent.mkdir(parents=True, exist_ok=True)
    Path(OUT_REPORT.format(city=city)).write_text(render_markdown(report), encoding="utf-8")
    Path(OUT_JSON.format(city=city)).parent.mkdir(parents=True, exist_ok=True)
    Path(OUT_JSON.format(city=city)).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    # 9. 图：按类型负荷持续曲线 + zone 对比柱状图
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    Path("docs/deliverables/figures").mkdir(parents=True, exist_ok=True)
    for bt, curve in sorted(type_curves.items()):
        sorted_c = np.sort(curve)[::-1]
        pct = np.arange(1, len(sorted_c) + 1) / len(sorted_c) * 100.0
        plt.plot(pct, sorted_c, label=bt)
    plt.xlabel("时间占比 %"); plt.ylabel("需求 kW"); plt.title(f"{city} 按类型负荷持续曲线")
    plt.legend(); plt.grid(alpha=0.3)
    plt.savefig(f"{OUT_FIG_PREFIX.format(city=city)}-duration-curve.png", dpi=150)
    plt.close()

    zids = [z["zone_id"] for z in zone_comparison]
    x = np.arange(len(zids))
    plt.bar(x - 0.2, [z["design_heat_load_kW"] for z in zone_comparison], width=0.4, label="设计负荷")
    plt.bar(x + 0.2, [z["physics_peak_kW"] for z in zone_comparison], width=0.4, label="物理峰值")
    plt.xticks(x, zids, rotation=45); plt.ylabel("kW"); plt.title(f"{city} zone 静态/动态峰值对比")
    plt.legend(); plt.grid(alpha=0.3)
    plt.savefig(f"{OUT_FIG_PREFIX.format(city=city)}-zone-peak.png", dpi=150)
    plt.close()

    print(f"[load-validation] {city} 完成: {len(zone_comparison)} zones, "
          f"密度 {summary['density_W_per_m2']} W/m², 耗时 {time.perf_counter()-t0:.1f}s")
    print(f"  报告: {OUT_REPORT.format(city=city)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: 冒烟验证脚本**

Run: `PYTHONPATH=. uv run python scripts/building_load_validation.py --help`
Expected: 帮助输出正常（真实数据验证在 Task 6）。

- [ ] **Step 5: 提交**

```bash
git add scripts/regen_npz.py scripts/building_load_validation.py
git commit -m "feat(scripts): npz 增量重生成 + 跨源负荷校验报告（zone 自洽断言 + 类型曲线图）"
```

---

### Task 6: 集成验证 + 版本与文档同步

**Files:**
- Modify: `pyproject.toml`、`frontend/package.json`、`frontend/package-lock.json`、`uv.lock`（版本 0.1.42 → 0.1.43）
- Modify: `docs/superpowers/specs/2026-08-10-building-thermal-params-design.md`（§4.2 扩展点注记）
- Modify: `composer/CLAUDE.md`（npz 键清单）、`DOCMAP.md`（如需）
- 前置：job 3734（西安全量重 compose）完成后执行

- [ ] **Step 1: 版本 bump 0.1.43（四处）**

Run: `sed -i 's/version = "0.1.42"/version = "0.1.43"/' pyproject.toml && sed -i 's/"version": "0.1.42"/"version": "0.1.43"/' frontend/package.json && sed -i 's/"version": "0.1.42"/"version": "0.1.43"/' frontend/package-lock.json && uv lock`
Expected: 四处版本一致（`grep -m1 version pyproject.toml` 等）。

- [ ] **Step 2: 西安 npz 重生成 + 校验报告（集成验证）**

Run（等 job 3734 完成——其 npz 为旧键，必须 regen）：

```bash
PYTHONPATH=. uv run python scripts/regen_npz.py 西安
PYTHONPATH=. uv run python scripts/building_load_validation.py 西安
```

Expected:
- regen 输出 `543,275 buildings -> npz rewritten`
- 报告脚本无 raise（zone 自洽断言通过），输出：
  - `docs/2026-08-11-xian-building-load-validation.md`
  - `data/derived/building-load-validation-xian.json`
  - `docs/deliverables/figures/building-load-xian-*.png`

- [ ] **Step 3: 数据核对**

Run: `uv run python -c "import json; r=json.load(open('data/derived/building-load-validation-xian.json')); print(r['summary'])"`
Expected 判据（对标 8/10 benchmark）：
- `density_W_per_m2` ≈ 43.4（±0.5，GBA 543k 栋口径）
- `zone_consistency_max_dev_pct` ≤ 0.01
- 类型级 `in_interval` 无 False（或 False 的类型有合理注释——era 混合导致越界时记录并评估）
- `n_zones` = 14（新 compose 口径）

- [ ] **Step 4: 全量验证**

Run: `uv run ruff check thermanexus/ thermasim/ contracts/ composer/ orchestration/ && uv run mypy --strict thermanexus/ thermasim/ contracts/ composer/ orchestration/`
Expected: 全过。

Run: `uv run pytest -q`（全量，~18min；或 `uv run pytest tests/composer tests/test_forge tests/test_demand.py tests/test_building_load_validation.py -q` 快速子集）
Expected: 全 PASS，覆盖率 ≥80%。

- [ ] **Step 5: 文档同步**

1. `docs/superpowers/specs/2026-08-10-building-thermal-params-design.md` §4.2"本期保持不动"→ 追加一行：
   `> 2026-08-11 已实现：npz 增加 design_heat_load_kW / dhw_avg_load_kW / persons（见 2026-08-11-building-stats-consumption-design.md）`
2. `composer/CLAUDE.md` 的 npz 键清单（如有）补 3 键；无清单则在 compose 相关章节补一句"npz 含逐栋热工数组（0.1.43+）"
3. `DOCMAP.md` 增加新 spec/plan/报告条目（如文档索引按惯例维护）

- [ ] **Step 6: 提交**

```bash
git add pyproject.toml frontend/package.json frontend/package-lock.json uv.lock docs/ composer/CLAUDE.md DOCMAP.md docs/superpowers/specs/2026-08-10-building-thermal-params-design.md
git commit -m "chore(release): 0.1.43 + building_stats 消费文档同步（npz 热工数组/校验报告/spec 扩展点注记）"
```

- [ ] **Step 7: 收尾（HANDOFF 更新）**

更新 `HANDOFF.md`：本批完成项（npz 数组/ComposeOutput/类型曲线/analysis/脚本/西安报告）、遗留（其余城市 regen --all 可选、tile 重生成待办、DHW 细化、C1 口径评估延后）。
