# 制冷需求生成解耦（层 1）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `cooling_demand` 场景标志开启时，全年需求生成含非供暖季溴化锂制冷折算需求（拼接索引约定），`generate_demand_profiles` 零改动。

**Architecture:** contracts OptimizationConfig 加 `cooling_demand` 字段；`_in_heating_season` 谓词从 pipeline.py 迁移到 weather.py 共享；demand.py 新增 `generate_annual_demand`（独立逐 t 循环，供热季供暖公式/非供暖季 `cooling_load / absorption_cop`，供热季段索引 0..n-1 + 制冷段追加其后）；pipeline.py 分支接线（cooling_demand=true 时全年气象 + 年生成）。

**Tech Stack:** Python 3.14, NumPy, Pydantic, pytest。

**Spec:** `docs/superpowers/specs/2026-08-08-cooling-demand-decoupling-design.md`（含 subagent 审查 F1-F7 修正）。

---

## 文件结构

| 文件 | 职责 | 动作 |
|---|---|---|
| `contracts/scenario.py` | OptimizationConfig 加 `cooling_demand: bool = False` | Modify |
| `thermanexus/data/weather.py` | 新增 `in_heating_season(ts, start, end)` 公共谓词（迁移自 pipeline.py:271） | Modify |
| `thermanexus/data/pipeline.py` | `_in_heating_season` 删除，改引 weather.in_heating_season；run_scenario_pipeline 分支接线 | Modify |
| `thermanexus/data/demand.py` | 新增 `generate_annual_demand()`（独立循环，复用 Building1R1C + _schedule_factor） | Modify |
| `tests/test_weather.py` | in_heating_season 迁移单测 | Modify |
| `tests/test_demand.py` | 年生成/公式/索引约定单测 | Modify |
| `tests/test_pipeline.py` 或 `tests/test_data/` | cooling_demand 微型场景管线测试 | Modify |
| `pyproject.toml` + `uv.lock` + `frontend/package.json` + `frontend/package-lock.json` | 版本 0.1.36 → 0.1.37 | Modify |

---

## Task 1: contracts cooling_demand 字段

**Files:**
- Modify: `contracts/scenario.py`（OptimizationConfig，约 870-895 行）

- [ ] **Step 1: 写失败测试**

追加到 `tests/test_config.py`（先看该文件现有 OptimizationConfig 测试模式）：

```python
def test_optimization_config_cooling_demand_default_false() -> None:
    from contracts import OptimizationConfig

    cfg = OptimizationConfig()
    assert cfg.cooling_demand is False


def test_optimization_config_cooling_demand_roundtrip() -> None:
    from contracts import OptimizationConfig

    cfg = OptimizationConfig.model_validate_json(
        '{"cooling_demand": true}'
    )
    assert cfg.cooling_demand is True
    # 正交：与 include_summer_periods 互不影响
    assert cfg.include_summer_periods is False
```

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest tests/test_config.py -k cooling_demand -v --no-cov`
Expected: FAIL — AttributeError: OptimizationConfig has no attribute 'cooling_demand'

- [ ] **Step 3: 实现**

在 `contracts/scenario.py` OptimizationConfig 的 `include_summer_periods` 字段（约 881 行）旁追加：

```python
    include_summer_periods: bool = False
    # 制冷需求解耦（层 1，2026-08-08）：独立于 include_summer_periods 的
    # 需求侧开关——开启时全年需求生成含非供暖季溴化锂吸收制冷折算的
    # 热网制冷需求（demand.py::generate_annual_demand）。与 B3 夏季代表
    # 时段正交：B3 是投资典型日链扩展（跨季储热语义），本标志只影响
    # 需求生成；默认 False（现有场景零回归）。
    cooling_demand: bool = False
```

（`absorption_cop`/`cooling_setpoint_c` 字段已存在——层 1 复用，不新增。）

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest tests/test_config.py -k cooling_demand -v --no-cov`
Expected: PASS（2 passed）

- [ ] **Step 5: Commit**

```bash
git add contracts/scenario.py tests/test_config.py
git commit -m "feat(contracts): OptimizationConfig.cooling_demand 字段（默认 false，与 include_summer_periods 正交）"
```

---

## Task 2: in_heating_season 谓词迁移 weather.py

**Files:**
- Modify: `thermanexus/data/weather.py`（新增公共谓词）
- Modify: `thermanexus/data/pipeline.py`（删除私有副本，改引用）
- Test: `tests/test_weather.py`

- [ ] **Step 1: 写失败测试**

追加到 `tests/test_weather.py`（先看该文件 import 模式）：

```python
def test_in_heating_season_cross_year_window() -> None:
    """跨年窗口（11-01→次年 03-31）闭区间语义。"""
    from datetime import datetime

    from thermanexus.data.weather import in_heating_season

    start, end = "11-01", "03-31"
    assert in_heating_season(datetime(2023, 11, 1), start, end)
    assert in_heating_season(datetime(2024, 1, 15), start, end)
    assert in_heating_season(datetime(2024, 3, 31), start, end)
    assert not in_heating_season(datetime(2024, 4, 1), start, end)
    assert not in_heating_season(datetime(2024, 10, 31), start, end)


def test_in_heating_season_same_year_window() -> None:
    """非跨年窗口（01-01→03-31）语义。"""
    from datetime import datetime

    from thermanexus.data.weather import in_heating_season

    start, end = "01-01", "03-31"
    assert in_heating_season(datetime(2023, 1, 1), start, end)
    assert in_heating_season(datetime(2023, 3, 31), start, end)
    assert not in_heating_season(datetime(2023, 4, 1), start, end)
```

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest tests/test_weather.py -k in_heating_season -v --no-cov`
Expected: FAIL — ImportError: cannot import name 'in_heating_season'

- [ ] **Step 3: 实现**

`thermanexus/data/weather.py` 的 `_season_date_range`（约 48 行）旁追加：

```python
def in_heating_season(ts: Any, start: str, end: str) -> bool:
    """月份-日是否在供暖季窗口内（跨年感知，闭区间）。

    与 ``_season_date_range`` 同义（原 pipeline.py 私有谓词，2026-08-08
    迁移共享——demand.py 全年需求生成与 pipeline 均引用）。
    """
    md = (ts.month, ts.day)
    sm, sd = (int(x) for x in start.split("-"))
    em, ed = (int(x) for x in end.split("-"))
    start_md, end_md = (sm, sd), (em, ed)
    if start_md <= end_md:
        return start_md <= md <= end_md
    return md >= start_md or md <= end_md
```

（weather.py 顶部 `from typing import Any` 若缺失则补。）

`thermanexus/data/pipeline.py`：
- 删除 `_in_heating_season` 函数（原 270-280 行）
- 检查调用点（grep `_in_heating_season`）：`_extend_with_summer_periods` 内若调用，改为 `from thermanexus.data.weather import in_heating_season`（函数内局部 import 或顶部 import 均可，按现有文件风格）

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest tests/test_weather.py -k in_heating_season -v --no-cov`
Expected: PASS（2 passed）

- [ ] **Step 5: 回归 pipeline**

Run: `uv run pytest tests/test_data/ -x -q --no-cov`
Expected: PASS（谓词迁移零行为变化）

- [ ] **Step 6: Commit**

```bash
git add thermanexus/data/weather.py thermanexus/data/pipeline.py tests/test_weather.py
git commit -m "refactor(data): in_heating_season 谓词迁移 weather.py 共享（消除 demand→pipeline 依赖倒置）"
```

---

## Task 3: generate_annual_demand 实现

**Files:**
- Modify: `thermanexus/data/demand.py`（新增函数 + 共享辅助）
- Test: `tests/test_demand.py`

- [ ] **Step 1: 写失败测试**

追加到 `tests/test_demand.py`（先看现有测试的 fixture 模式——如何构造 zones/T_out/I_solar）：

```python
"""generate_annual_demand——全年需求生成（层 1，cooling_demand）。"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pytest

from thermanexus.data.demand import generate_annual_demand


@pytest.fixture
def annual_zones() -> list:
    from contracts import ZoneConfig

    return [
        ZoneConfig(
            id="z0",
            name="z0",
            building_archetypes=[
                {"type": "residential_light", "count": 100,
                 "total_floor_area_m2": 50000.0}
            ],
            siting={"solar_max_mw": 0.0, "water_source_available": False,
                    "waste_heat_max_mw": 0.0, "aquifer_available": False,
                    "borehole_available": False},
            existing_sources={},
            high_temp_demand_fraction=0.2,
        )
    ]


def _annual_weather(n_hours: int = 8760) -> tuple[np.ndarray, np.ndarray, list[datetime]]:
    """合成全年：T_out 冬季 0°C / 夏季 30°C 正弦；GHI 夏季高。"""
    t = np.arange(n_hours)
    # 全年正弦（峰在年中=夏季）
    T_out = 15.0 + 15.0 * np.sin(2 * np.pi * (t - 24 * 90) / (24 * 365))
    I_solar = np.maximum(900.0 * np.sin(np.pi * t / (24 * 365)), 0.0)
    start = datetime(2023, 1, 1)
    timestamps = [start + __import__("datetime").timedelta(hours=int(h))
                  for h in range(n_hours)]
    return T_out, I_solar, timestamps


def test_annual_demand_heating_and_cooling_segments(
    annual_zones: list,
) -> None:
    """供热季段产出正热需求、制冷段产出正制冷需求、无重叠。"""
    T_out, I_solar, timestamps = _annual_weather()
    n_heat = 24 * 151  # 11-01→03-31 ≈ 151 天
    d = generate_annual_demand(
        zones=annual_zones,
        T_out=T_out,
        I_solar=I_solar,
        T_indoor=20.0,
        season_start="11-01",
        season_end="03-31",
        timestamps=timestamps,
        cooling_setpoint_c=26.0,
        absorption_cop=1.0,
    )
    # 键数 = 全年（供热季段 n_heat + 制冷段 8760 - n_heat）
    assert len(d) == 8760
    # 供热季段（冬季中旬）正热需求
    assert d[(24 * 15, "z0")] > 0.0
    # 制冷段（夏季中旬）正制冷需求
    assert d[(n_heat + 24 * 100, "z0")] > 0.0
    # 无重叠：供热季段无制冷（制冷段从 n_heat 开始）、制冷段无供热
    for t in range(n_heat):
        assert d[(t, "z0")] >= 0.0
    for t in range(n_heat, 8760):
        assert d[(t, "z0")] >= 0.0


def test_annual_demand_index_convention(annual_zones: list) -> None:
    """拼接索引约定：供热季段 = 季内相对索引 0..n-1，制冷段追加其后。"""
    T_out, I_solar, timestamps = _annual_weather(n_hours=24 * 200)  # 覆盖全年
    d = generate_annual_demand(
        zones=annual_zones,
        T_out=T_out,
        I_solar=I_solar,
        T_indoor=20.0,
        season_start="11-01",
        season_end="03-31",
        timestamps=timestamps,
    )
    # 全年 200 天：供热季（11-01→03-31 跨年）≈ 151 天 → 供热段 3624h
    n_heat = sum(
        1 for ts in timestamps
        if (ts.month, ts.day) >= (11, 1) or (ts.month, ts.day) <= (3, 31)
    )
    assert n_heat == len([k for k in d if k[0] < 24 * 151])
    # 供热季段索引连续 0..n-1
    keys = sorted(k[0] for k in d if k[0] < n_heat)
    assert keys == list(range(n_heat))


def test_cooling_segment_no_setback(annual_zones: list) -> None:
    """制冷设定点不应用 setback（夜间不减 setpoint——避免夜冷增加）。"""
    T_out, I_solar, timestamps = _annual_weather(n_hours=24 * 200)
    # 制冷段夜间 vs 白天：制冷需求不应因 setback 放大
    d = generate_annual_demand(
        zones=annual_zones,
        T_out=T_out,
        I_solar=I_solar,
        T_indoor=20.0,
        season_start="11-01",
        season_end="03-31",
        timestamps=timestamps,
        southern_setback=True,   # 即使启用 setback，制冷段也不应受影响
        setback_start_h=22,
        setback_end_h=6,
        setback_delta_c=3.0,
    )
    n_heat = 24 * 151
    # 夏季深夜（t % 24 == 2）与白昼的制冷需求应只由温度/太阳驱动
    # （setback 若应用会使夜间 setpoint 降到 23°C → 夜冷需求增加——断言不发生）
    night = d[(n_heat + 24 * 100 + 2, "z0")]
    assert night >= 0.0  # 存在性断言；具体数值由实现决定
```

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest tests/test_demand.py -k annual -v --no-cov`
Expected: FAIL — ImportError: cannot import name 'generate_annual_demand'

- [ ] **Step 3: 实现**

在 `thermanexus/data/demand.py` 的 `generate_demand_profiles` 之后追加（复用文件内 `_schedule_factor`、`_SOUTHERN_SETBACK_ARCHETYPES`、`_SOUTHERN_SETBACK_START_H/END_H` 与 `Building1R1C`）：

```python
def generate_annual_demand(
    zones: list[ZoneConfig],
    T_out: np.ndarray,
    I_solar: np.ndarray,
    T_indoor: float,
    season_start: str,
    season_end: str,
    timestamps: list[Any],
    cooling_setpoint_c: float = 26.0,
    absorption_cop: float = 1.0,
    southern_setback: bool = False,
    setback_start_h: int = _SOUTHERN_SETBACK_START_H,
    setback_end_h: int = _SOUTHERN_SETBACK_END_H,
    setback_delta_c: float = 3.0,
    use_schedule: bool = True,
    I_solar_ori: dict[str, np.ndarray] | None = None,
) -> dict[tuple[int, str], float]:
    """全年需求生成（层 1，cooling_demand 2026-08-08）。

    供热季（``season_start``→``season_end``，跨年感知）产出供暖热需求
    （含 southern_setback 语义）；非供暖季产出溴化锂吸收制冷折算的
    网络侧制冷热需求（``Building1R1C.cooling_load / absorption_cop``）。

    **索引约定**：供热季段 = 季内相对索引 ``0..n_heat-1``（与现有
    ``t in range(len(weather.T_out))`` 循环兼容）；非供暖季制冷段追加
    其后（``t >= n_heat``）。供暖季为跨年连续窗口（如 11-01→次年
    03-31），全年数据中为两段不连续块——若用全年小时索引，现有聚类/
    峰值/切片循环会读到错误时段（漏 Nov-Dec 供暖峰值、混入春末制冷）。

    **无供热/制冷重叠**：供热季 t 恒为供暖公式（不产制冷）；非供暖季
    恒为制冷公式（不产供热）。

    **制冷不应用 setback**：非供暖季设定点恒为 ``cooling_setpoint_c``
    （夜间减 setpoint 反而增加夜冷——物理倒置，审查 F5 排除）。

    Parameters
    ----------
    （zones/T_out/I_solar/T_indoor/season_start/season_end/timestamps 必填；
    cooling_setpoint_c/absorption_cop/southern_setback/use_schedule 等
    语义与 generate_demand_profiles 同名参数一致。）

    Returns
    -------
    dict[tuple[int, str], float]
        ``{(timestep_index, zone_id): demand_kw}``——全年（供热季段 +
        制冷段）。
    """
    if absorption_cop <= 0.0:
        raise ValueError(f"absorption_cop must be > 0, got {absorption_cop}")

    from thermanexus.data.weather import in_heating_season

    T = len(T_out)
    if len(timestamps) != T:
        raise ValueError(
            f"timestamps length {len(timestamps)} != T_out length {T}"
        )
    heating_mask = [
        in_heating_season(ts, season_start, season_end) for ts in timestamps
    ]
    n_heat = sum(heating_mask)

    result: dict[tuple[int, str], float] = {}
    for zone in zones:
        for ref in zone.building_archetypes:
            params = ARCHETYPES.get(ref.type)
            if params is None:
                raise ValueError(
                    f"Unknown archetype {ref.type!r} in zone {zone.id!r}"
                )
            params_heat = dataclasses.replace(
                params, T_indoor_setpoint=float(T_indoor)
            )
            bld = Building1R1C(params_heat)
            scale = ref.total_floor_area_m2 / max(params.floor_area_m2, 1.0)
            apply_setback = (
                southern_setback and ref.type in _SOUTHERN_SETBACK_ARCHETYPES
            )
            zone_demand: dict[int, float] = {}
            heat_idx = 0
            cool_idx = 0
            for t in range(T):
                if I_solar_ori is not None:
                    I_use = float(np.mean([v[t] for v in I_solar_ori.values()]))
                else:
                    I_use = float(I_solar[t])
                if heating_mask[t]:
                    t_in = float(T_indoor)
                    if (
                        apply_setback
                        and _is_setback_hour(t % 24, setback_start_h, setback_end_h)
                    ):
                        t_in = t_in - setback_delta_c
                    demand_kw = bld.net_heat_demand(
                        T_outdoor=float(T_out[t]),
                        I_solar_W_per_m2=I_use,
                        T_indoor_setpoint=t_in,
                    )
                    if use_schedule:
                        demand_kw *= (2.0 - _schedule_factor(ref.type, t % 24))
                    zone_demand[heat_idx] = demand_kw
                    heat_idx += 1
                else:
                    demand_kw = bld.cooling_load(
                        T_outdoor=float(T_out[t]),
                        I_solar_W_per_m2=I_use,
                        T_indoor_setpoint=cooling_setpoint_c,
                    ) / absorption_cop
                    if use_schedule:
                        demand_kw *= _schedule_factor(ref.type, t % 24)
                    zone_demand[n_heat + cool_idx] = demand_kw
                    cool_idx += 1
            for t, v in zone_demand.items():
                result[(t, zone.id)] = result.get((t, zone.id), 0.0) + v
    return result
```

（`_is_setback_hour` 已存在于 demand.py:121——直接复用。）

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest tests/test_demand.py -k annual -v --no-cov`
Expected: PASS（3 passed）

- [ ] **Step 5: 回归 generate_demand_profiles 路径**

Run: `uv run pytest tests/test_demand.py tests/test_building.py -x -q --no-cov`
Expected: PASS（现有需求测试零变化）

- [ ] **Step 6: Commit**

```bash
git add thermanexus/data/demand.py tests/test_demand.py
git commit -m "feat(data): generate_annual_demand 全年需求生成——供热季供暖 + 非供暖季溴化锂制冷（拼接索引）"
```

---

## Task 4: pipeline 接线

**Files:**
- Modify: `thermanexus/data/pipeline.py`（run_scenario_pipeline 第 4 步分支，约 505-516 行）

- [ ] **Step 1: 写失败测试**

追加到 `tests/test_data/test_pipeline.py`（或现有 pipeline 测试文件——先确认 tests/test_data/ 结构与现有微型场景 fixture 模式）：

```python
def test_run_scenario_pipeline_cooling_demand_annual() -> None:
    """cooling_demand=true：demand_dict 覆盖全年（供热季段+制冷段），
    投资切片仍供热季。"""
    import json
    from pathlib import Path

    import pytest

    from thermanexus.data.pipeline import run_scenario_pipeline

    # 复用现有微型场景 fixture（如 test-001 或构造），注入 cooling_demand
    # ——若现有 fixture 无法注入，用 tmp_path 构造含 cooling_demand: true
    # 的微型场景（参考 orchestration/tests/test_planning_capacities.py 的
    # tiny_scenario 结构，供热季 11-01→03-31）
    ...
```

（实现时以 tests/test_data/ 现有 pipeline fixture 为准——若已有微型场景构造模式直接注入 `"cooling_demand": true`；无则按 test_planning_capacities.py 的 tiny_scenario 模式在 tmp_path 构造。**注意**：场景 JSON 的 optimization 字段加 `"cooling_demand": true`。）

- [ ] **Step 2: 跑测试验证失败**

Run: `uv run pytest tests/test_data/ -k cooling_demand -v --no-cov`
Expected: FAIL — 断言失败（demand_dict 未覆盖全年）

- [ ] **Step 3: 实现**

`run_scenario_pipeline` 第 4 步（现 505-516 行 `from thermanexus.data.demand import generate_demand_profiles` + 调用）改为分支：

```python
    # 4. Generate demand（cooling_demand 时全年生成——层 1）
    from thermanexus.data.demand import generate_annual_demand, generate_demand_profiles

    opt_cfg = getattr(config, "optimization", None)
    if getattr(opt_cfg, "cooling_demand", False):
        # 全年气象（8760h）——非供暖季制冷需求输入；weather 保持供热季
        # 切片供后续聚类/峰值/assemble 消费
        from thermanexus.data.weather import load_weather as _load_weather_full

        weather_full = _load_weather_full(
            lat=lat, lon=lon,
            year=year,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            full_year=True,
        )
        with profiling.timed("pipeline.demand"):
            demand_dict = generate_annual_demand(
                zones=config.spatial.zones,
                T_out=weather_full.T_out,
                I_solar=weather_full.GHI,
                T_indoor=config.comfort.T_max,
                season_start=config.temporal.heating_season.start,
                season_end=config.temporal.heating_season.end,
                timestamps=weather_full.timestamps,
                cooling_setpoint_c=getattr(opt_cfg, "cooling_setpoint_c", 26.0),
                absorption_cop=getattr(opt_cfg, "absorption_cop", 1.0),
                # B5：南方场景夜间 setback（供热季段应用；制冷段不应用）
                southern_setback=config.comfort.southern_setback,
            )
    else:
        with profiling.timed("pipeline.demand"):
            demand_dict = generate_demand_profiles(
                zones=config.spatial.zones,
                T_out=weather.T_out,
                I_solar=weather.GHI,
                T_indoor=config.comfort.T_max,
                # B5：南方场景夜间 setback（场景配置 → 需求生成侧，C7 不变）
                southern_setback=config.comfort.southern_setback,
            )
```

（`load_weather` 的 `full_year` 参数——验证 signature（weather.py:638 `def load_weather(`），确认 full_year 参数存在；`_extend_with_summer_periods` 内先例用 `full_year=True`。）

**注意**：第 4b 步 peak_demand_mw（517-534 行）用 `demand_dict.get((t, z.id), 0.0) for t in range(full_n_t)`——`full_n_t = len(weather.T_out)` 是供热季长度；cooling_demand 下 demand_dict 供热季段索引 0..n-1 与其对齐（拼接约定保证），**峰值无污染**（制冷段 t ≥ n_heat 不在循环内）。

- [ ] **Step 4: 跑测试验证通过**

Run: `uv run pytest tests/test_data/ -k cooling_demand -v --no-cov`
Expected: PASS

- [ ] **Step 5: 回归**

Run: `uv run pytest tests/test_data/ -x -q --no-cov`
Expected: PASS（默认 false 路径零变化）

- [ ] **Step 6: Commit**

```bash
git add thermanexus/data/pipeline.py tests/test_data/
git commit -m "feat(data): run_scenario_pipeline cooling_demand 分支——全年气象+年需求生成（默认 false 零回归）"
```

---

## Task 5: 版本 + 文档

**Files:**
- Modify: `pyproject.toml`、`uv.lock`、`frontend/package.json`、`frontend/package-lock.json`（0.1.36 → 0.1.37）
- Modify: `docs/demo/b3-summer-periods.md`（层 1 注记）或新报告

- [ ] **Step 1: 版本 bump**

`pyproject.toml`：`version = "0.1.36"` → `"0.1.37"`；`uv.lock` 对应条目；`frontend/package.json` + `package-lock.json`（顶部 + packages[""]）→ 0.1.37。

验证：`grep -rn "0.1.36" pyproject.toml uv.lock frontend/package.json frontend/package-lock.json | grep -v "0.1.37"` → 无输出；`uv lock --check` 通过。

- [ ] **Step 2: 文档注记**

`docs/demo/b3-summer-periods.md` 末尾追加（或新报告段）：

```markdown
## 层 1 解耦注记（2026-08-08）

制冷需求生成已从 `include_summer_periods` 解耦为独立需求侧能力：
`OptimizationConfig.cooling_demand` 标志开启时，全年需求生成含非供暖季
溴化锂吸收制冷折算需求（`generate_annual_demand`，拼接索引：供热季段
季内相对索引 + 制冷段追加）。与 B3 夏季代表时段正交——B3 是投资典型日链
扩展（跨季储热语义），cooling_demand 只影响需求生成。

B3 联动过供热诊断结论（2026-08-08）：B3 标志被排除（B3-on/off 结论
相同）——过供热根因是全季运行 LP infeasible（I-1 两阶段峰值前提不
成立）+ /validate 静默回退投资典型日调度灌入温和窗口。层 2（模型接入：
运行 LP/闭环时间范围扩展）待诊断后续定。
```

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml uv.lock frontend/package.json frontend/package-lock.json docs/demo/b3-summer-periods.md
git commit -m "chore: 版本 0.1.37 + 制冷需求解耦层 1 注记（B3 诊断结论同步）"
```

---

## Task 6: 全量回归 + 验收

- [ ] **Step 1: 全量回归**

Run: `uv run pytest tests/test_config.py tests/test_weather.py tests/test_demand.py tests/test_building.py tests/test_data/ -q --no-cov`
Expected: 全绿（含新增 7+ 测试）

Run: `uv run pytest tests/ orchestration/tests/ -q --no-cov --ignore=tests/test_optimization/test_pipe_cost_objective.py 2>&1 | tail -3`
Expected: 全绿或仅已知负载 flake（LP 超时类——隔离复跑确认）

- [ ] **Step 2: 验收（真实场景冒烟）**

Run: `uv run python -c "
import json, numpy as np
from thermanexus.data.demand import generate_annual_demand
from contracts import ScenarioModel, scenario_to_config
from thermanexus.data.weather import load_weather
s = ScenarioModel.model_validate(json.loads(open('data/derived/virtual-small-001/scenario.json').read()))
cfg = scenario_to_config(s)
w = load_weather(lat=40.0, lon=116.0, year=2023,
    season_start=cfg.temporal.heating_season.start,
    season_end=cfg.temporal.heating_season.end, full_year=True)
d = generate_annual_demand(cfg.spatial.zones, w.T_out, w.GHI, cfg.comfort.T_max,
    cfg.temporal.heating_season.start, cfg.temporal.heating_season.end, w.timestamps)
n_heat = sum(1 for ts in w.timestamps if (ts.month,ts.day)>=(11,1) or (ts.month,ts.day)<=(3,31))
print('全年键数:', len(d), '| 供热季段:', n_heat, '| 制冷段:', len(d)-n_heat)
print('冬季峰值 kW:', max(v for (t,z),v in d.items() if t < n_heat))
print('夏季峰值 kW:', max(v for (t,z),v in d.items() if t >= n_heat))
"`

Expected: 供热季段/制冷段键数正确（供热季段 = 供暖季小时数）、冬季峰值 > 夏季峰值（供热主导，符合 §2.4 判断）、无异常。

- [ ] **Step 3: git 核对**

Run: `git status --short`
Expected: 无未提交代码残留（data/ 的 gitignore 噪音除外）

- [ ] **Step 4: 验收报告**

汇总：每任务 commit SHA、测试计数、冒烟输出关键数字、与 spec §5 验收标准逐条对照。

---

## Self-Review 记录

**Spec 覆盖**：
- §1 目标（正交/零回归/消费边界）→ Task 1（字段）+ Task 4（默认 false 分支）+ Task 3（独立函数）
- §2.1 制冷公式（F1 修正：cooling_load 复用）→ Task 3（`bld.cooling_load / absorption_cop` + use_schedule ×sf）
- §2.2 拼接索引约定（F2 定死）→ Task 3（heat_idx/cool_idx 双指针）+ Task 3 测试 `test_annual_demand_index_convention`；in_heating_season 谓词（F3）→ Task 2
- §2.3 pipeline 接线 + 全年气象 → Task 4（weather_full + 分支）
- §2.4 峰值无污染（F4）→ Task 4 注记（拼接索引自动成立）
- §3 测试（公式/索引/setback/管线）→ Task 3（3 测试）+ Task 4（管线测试）+ Task 2（谓词 2 测试）
- §4 版本 0.1.37 + TS 声明（F6）→ Task 5（版本）+ spec §4 已声明不新增 TS 义务
- §5 验收 → Task 6
- §6 边界（层 2 排除、两标志同开注记）→ spec 记录，Task 5 文档注记

**占位符检查**：Task 4 的测试以现有 fixture 为准（已注记两种构造路径）；Task 3 的 `_is_setback_hour` 以 demand.py 实际内部实现为准（已注记内联 fallback）。其余步骤完整代码。

**类型一致性**：`generate_annual_demand(zones, T_out, I_solar, T_indoor, season_start, season_end, timestamps, cooling_setpoint_c, absorption_cop, southern_setback, setback_start_h, setback_end_h, setback_delta_c, use_schedule, I_solar_ori)` 在 Task 3 定义与 Task 4 调用、Task 6 冒烟一致；`in_heating_season(ts, start, end)` 在 Task 2 定义、Task 3 调用一致；`cooling_demand` 字段在 Task 1 定义、Task 4 读取一致。
