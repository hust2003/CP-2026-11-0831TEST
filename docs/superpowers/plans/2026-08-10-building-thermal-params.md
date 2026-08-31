# 逐栋建筑热工参数补充（composer 全链路）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 composer 逐栋建筑输出补充 24 个热工/末端/时段/水力学参数（依据《供热工程》17 章），并接入 contracts、thermasim 仿真、meta.json 统计与前端展示。

**Architecture:** 静态参数存值（building_factory 主 rng 生成落 gpkg），时变曲线存 seed（contracts/schedule.py 纯函数确定性重建）。npz 保持不动（未来优化层扩展点文档化），meta.json 新增 building_stats zone 聚合（优化层预备）。

**Tech Stack:** Python 3.14、geopandas/pyogrio（gpkg）、NumPy、Pydantic（contracts）、pytest、ruff/mypy --strict。

**Spec:** `docs/superpowers/specs/2026-08-10-building-thermal-params-design.md`

**测试运行基础命令：**
```bash
uv run pytest tests/test_contracts/ -v          # contracts 测试
uv run pytest tests/composer/ -v                # composer 测试
uv run pytest tests/test_thermasim/ -v          # thermasim 测试
uv run ruff check contracts/ composer/ thermasim/ tests/test_contracts/ tests/composer/ tests/test_thermasim/
uv run mypy --strict contracts/ composer/ thermasim/
```

**环境注意：** 根 `conftest.py` 已设 OMP/OPENBLAS 线程数守卫；独立脚本（如重 compose 西安）运行时不要覆盖。

---

## 文件结构总览

| 文件 | 职责 |
|---|---|
| `contracts/schedule.py`（新建） | 时变曲线纯函数：occupancy_curve / dhw_hourly_factor / quality_adjust_curve / parse_design_temps |
| `contracts/sim_spec.py` | BuildingSpec 新增 24 字段（带默认值）；envelope_to_rc 逐栋优先 |
| `contracts/physical.py` | BuildingRecord 新增字段（带默认值，slots dataclass） |
| `contracts/scenario.py` | ScenarioModel 新增 `building_stats` 配置块（优化层预备） |
| `composer/constants.py` | qf 分类型表（附录 6-1）、末端默认表、人均面积、DHW 定额区间、schedule 映射、era→节能等级 |
| `composer/building_factory.py` | 生成新列（Step 4 后追加） |
| `composer/gpkg_writer.py` | `_BUILDING_COLUMNS_FRONTEND` 扩展 27 列（24 新 + building_type/era/climate_zone） |
| `composer/pipeline.py` | `_compute_building_stats()` zone 聚合 → meta |
| `composer/meta_writer.py` | `building_stats` 可选块 |
| `composer/validation.py` | 新参数范围校验 |
| `thermasim/data/composer_bridge.py` | 新列映射 + 默认值 |
| `thermasim/simulation/building_ensemble.py` | occupancy 时变内热、DHW 小时负荷 |
| `thermasim/simulation/engine.py` | step() 调用点接线（occupancy/DHW） |
| `frontend/types/city.ts` | BuildingProps 新字段 |
| `frontend/components/city/*` | 侧边栏详情卡片（最小） |
| `tests/test_contracts/test_schedule.py`（新建） | schedule 纯函数测试 |
| `tests/test_contracts/test_sim_spec_fields.py`（新建） | BuildingSpec 字段 + envelope_to_rc 测试 |
| `tests/composer/test_building_factory_thermal.py`（新建） | 新列生成测试 |
| `tests/composer/test_building_stats.py`（新建） | building_stats 聚合测试 |
| `tests/test_thermasim/test_composer_bridge.py` | bridge 映射测试（扩展） |
| `tests/test_thermasim/test_building_ensemble.py` | occupancy/DHW 测试（扩展） |

---

## Task 1: contracts/schedule.py — 时变曲线纯函数模块

**Files:**
- Create: `contracts/schedule.py`
- Test: `tests/test_contracts/test_schedule.py`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_contracts/test_schedule.py
"""contracts/schedule.py 纯函数测试。"""
import numpy as np
import pytest

from contracts.schedule import (
    dhw_hourly_factor,
    occupancy_curve,
    parse_design_temps,
    quality_adjust_curve,
)


def test_occupancy_curve_shape_and_range():
    for stype in ("residential_24h", "office", "school", "commercial",
                  "industrial_shift", "public_24h"):
        for season in ("winter", "summer"):
            for weekday in (True, False):
                c = occupancy_curve(stype, season, weekday, seed=42)
                assert c.shape == (24,)
                assert c.min() >= 0.0 and c.max() <= 1.0


def test_occupancy_seed_deterministic():
    c1 = occupancy_curve("office", "winter", True, seed=7)
    c2 = occupancy_curve("office", "winter", True, seed=7)
    assert np.array_equal(c1, c2)


def test_occupancy_seed_varies():
    c1 = occupancy_curve("office", "winter", True, seed=7)
    c2 = occupancy_curve("office", "winter", True, seed=8)
    assert not np.array_equal(c1, c2)


def test_office_peaks_daytime():
    c = occupancy_curve("office", "winter", True, seed=42)
    # 办公建筑白天（9-17h）占用率应显著高于凌晨（0-5h）
    assert c[9:17].mean() > c[0:5].mean() + 0.2


def test_residential_night_occupancy():
    c = occupancy_curve("residential_24h", "winter", True, seed=42)
    # 住宅夜间（20-23h）占用率不低于白天均值
    assert c[20:23].mean() >= c[9:17].mean() * 0.8


def test_dhw_hourly_factor_shape_double_peak():
    f = dhw_hourly_factor("residential_24h", seed=42)
    assert f.shape == (24,)
    assert f.min() >= 0.0
    # 早峰（7-9h）与晚峰（18-22h）应为局部高点
    assert f[7:9].mean() > f[3:5].mean()
    assert f[18:22].mean() > f[12:14].mean()


def test_dhw_hourly_factor_total_conserved():
    """峰移+归一化守恒：所有 seed 的 24h 和相同且 ≈24。"""
    sums = {seed: float(dhw_hourly_factor("residential_24h", seed).sum())
            for seed in (1, 2, 3, 4, 5)}
    assert len(set(sums.values())) == 1
    assert sums[1] == pytest.approx(24.0, abs=0.05)


def test_parse_design_temps():
    assert parse_design_temps("95/70") == (95.0, 70.0)
    assert parse_design_temps("45/35") == (45.0, 35.0)
    with pytest.raises(ValueError):
        parse_design_temps("garbage")


def test_quality_adjust_curve_anchor():
    """t_w = t_w' 时供水温度等于设计值（式 11-16 锚点）。"""
    tg = quality_adjust_curve(
        tn=18.0, tw_prime=-10.0, b=0.3, dt_s=64.5, dt_j=25.0,
        connection="direct",
    )
    # t_w = t_w' → Q̄ = 1 → τ1 = t_g'（直接连接无混水，Δt_w'=0）
    assert tg(-10.0) == pytest.approx(95.0, abs=0.5)


def test_quality_adjust_curve_at_warm_weather():
    """t_w = 5°C（停供温度）时供水温度显著低于设计值。"""
    tg = quality_adjust_curve(
        tn=18.0, tw_prime=-10.0, b=0.3, dt_s=64.5, dt_j=25.0,
        connection="direct",
    )
    assert tg(5.0) < 60.0
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_contracts/test_schedule.py -v`
Expected: FAIL（ModuleNotFoundError: No module named 'contracts.schedule'）

- [ ] **Step 3: 实现 contracts/schedule.py**

```python
"""时变需求曲线生成 —— 纯函数模块（零项目依赖，composer/thermasim 共享）。

静态参数存值，时变曲线存 seed：调用方只存 ``schedule_type`` + ``schedule_seed``，
加载时用本模块确定性重建 24h 曲线（同 seed 逐位相同）。
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

# 各 schedule_type 的基础占用率曲线（24h，workday 形态；weekend 在生成时缩放）
# 取值依据《供热工程》§11 间歇调节 + §6.1 热水昼夜周期（图 6-1 双峰）。
_BASE_OCCUPANCY: dict[str, np.ndarray] = {
    "residential_24h": np.array(
        [0.90, 0.92, 0.93, 0.94, 0.93, 0.88, 0.70, 0.55, 0.40, 0.35, 0.32, 0.30,
         0.30, 0.32, 0.34, 0.38, 0.45, 0.55, 0.62, 0.72, 0.80, 0.86, 0.90, 0.92]
    ),
    "office": np.array(
        [0.05, 0.04, 0.04, 0.04, 0.05, 0.08, 0.15, 0.45, 0.85, 0.95, 0.95, 0.90,
         0.88, 0.90, 0.92, 0.92, 0.88, 0.70, 0.40, 0.20, 0.12, 0.08, 0.06, 0.05]
    ),
    "commercial": np.array(
        [0.05, 0.04, 0.04, 0.04, 0.04, 0.05, 0.08, 0.15, 0.35, 0.55, 0.70, 0.78,
         0.80, 0.82, 0.85, 0.85, 0.82, 0.75, 0.62, 0.48, 0.35, 0.22, 0.12, 0.07]
    ),
    "school": np.array(
        [0.02, 0.02, 0.02, 0.02, 0.02, 0.03, 0.10, 0.60, 0.95, 0.98, 0.95, 0.85,
         0.75, 0.70, 0.72, 0.75, 0.65, 0.30, 0.12, 0.08, 0.06, 0.04, 0.03, 0.02]
    ),
    "industrial_shift": np.array(
        [0.10, 0.10, 0.10, 0.10, 0.12, 0.60, 0.95, 0.98, 0.96, 0.90, 0.88, 0.85,
         0.50, 0.45, 0.80, 0.95, 0.96, 0.90, 0.70, 0.30, 0.15, 0.12, 0.10, 0.10]
    ),
    "public_24h": np.array(
        [0.55, 0.50, 0.48, 0.48, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.78, 0.80,
         0.80, 0.80, 0.82, 0.82, 0.80, 0.78, 0.75, 0.72, 0.68, 0.64, 0.60, 0.57]
    ),
}

# DHW 小时系数（教材图 6-1 双峰形态：早 7-9、晚 18-22）
_BASE_DHW: dict[str, np.ndarray] = {
    "residential_24h": np.array(
        [0.020, 0.018, 0.016, 0.015, 0.015, 0.020, 0.050, 0.095, 0.085, 0.045,
         0.030, 0.028, 0.028, 0.030, 0.032, 0.035, 0.040, 0.050, 0.075, 0.100,
         0.095, 0.065, 0.040, 0.028]
    ),
    "office": np.array(
        [0.005, 0.005, 0.005, 0.005, 0.005, 0.010, 0.050, 0.090, 0.090, 0.075,
         0.055, 0.050, 0.055, 0.060, 0.060, 0.055, 0.045, 0.030, 0.020, 0.015,
         0.010, 0.008, 0.006, 0.005]
    ),
    "commercial": np.array(
        [0.010, 0.010, 0.008, 0.008, 0.008, 0.012, 0.040, 0.070, 0.070, 0.060,
         0.055, 0.055, 0.060, 0.060, 0.060, 0.055, 0.050, 0.045, 0.040, 0.040,
         0.045, 0.055, 0.045, 0.020]
    ),
    "school": np.array(
        [0.005, 0.005, 0.005, 0.005, 0.005, 0.010, 0.045, 0.075, 0.075, 0.060,
         0.050, 0.050, 0.055, 0.060, 0.060, 0.055, 0.045, 0.030, 0.020, 0.015,
         0.010, 0.008, 0.006, 0.005]
    ),
    "industrial_shift": np.array(
        [0.008, 0.008, 0.008, 0.008, 0.010, 0.040, 0.070, 0.070, 0.060, 0.055,
         0.055, 0.060, 0.055, 0.050, 0.055, 0.060, 0.060, 0.055, 0.045, 0.030,
         0.015, 0.010, 0.008, 0.008]
    ),
    "public_24h": np.array(
        [0.025, 0.020, 0.018, 0.018, 0.020, 0.030, 0.060, 0.075, 0.070, 0.055,
         0.045, 0.045, 0.048, 0.050, 0.052, 0.055, 0.060, 0.065, 0.070, 0.065,
         0.055, 0.045, 0.035, 0.028]
    ),
}

# 周末缩放（住宅/公共 24h 型不变；办公/学校周末大幅降低；商业略降）
WEEKEND_FACTOR: dict[str, float] = {
    "residential_24h": 1.0,
    "office": 0.25,
    "commercial": 0.75,
    "school": 0.15,
    "industrial_shift": 0.3,
    "public_24h": 1.0,
}

_AMPLITUDE_NOISE: float = 0.15  # 幅值 ±15%
_HOUR_SHIFT_MAX: int = 1       # 峰时偏移 ±1h


def occupancy_curve(
    schedule_type: str, season: str, weekday: bool, seed: int
) -> np.ndarray:
    """重建 24h 占用率曲线 [0,1]（含逐栋扰动，确定性）。

    Parameters
    ----------
    schedule_type : str
        ``residential_24h`` / ``office`` / ``commercial`` / ``school`` /
        ``industrial_shift`` / ``public_24h``。
    season : str
        ``"winter"`` 或 ``"summer"``（夏季夜间占用略降）。
    weekday : bool
        True=工作日，False=周末（周末按 ``WEEKEND_FACTOR`` 缩放）。
    seed : int
        逐栋种子——确定性扰动源（同 seed 逐位相同）。

    Returns
    -------
    np.ndarray
        shape (24,) float，每小时占用率 ∈ [0,1]。
    """
    base = _BASE_OCCUPANCY[schedule_type].astype(float).copy()
    if not weekday:
        base = base * WEEKEND_FACTOR[schedule_type]
    if season == "summer":
        base = base * 0.92  # 夏季夜间开窗/户外活动略降占用

    rng = np.random.default_rng(seed)
    amp = 1.0 + rng.uniform(-_AMPLITUDE_NOISE, _AMPLITUDE_NOISE)
    shift = int(rng.integers(-_HOUR_SHIFT_MAX, _HOUR_SHIFT_MAX + 1))
    if shift != 0:
        base = np.roll(base, shift)

    return np.clip(base * amp, 0.0, 1.0)


def dhw_hourly_factor(schedule_type: str, seed: int) -> np.ndarray:
    """重建 24h 热水小时系数曲线（教材图 6-1 双峰）。

    扰动只改形状、不改日总量权重：返回曲线满足 Σ == 24（小时系数，
    mean≈1）的守恒约束（峰移后按基准 Σ 归一化；周末缩放由 Task 9 在
    日总量层应用 ``WEEKEND_FACTOR``）。
    """
    base = _BASE_DHW[schedule_type].astype(float).copy()

    rng = np.random.default_rng(seed)
    shift = int(rng.integers(-_HOUR_SHIFT_MAX, _HOUR_SHIFT_MAX + 1))
    if shift != 0:
        base = np.roll(base, shift)

    # 归一化回基准 Σ=24（守恒：日耗热量由 dhw_unit × persons 决定）
    target = float(_BASE_DHW[schedule_type].sum())
    total = float(base.sum())
    if total > 0:
        base = base * (target / total)
    return base


def parse_design_temps(design_supply_return_C: str) -> tuple[float, float]:
    """解析 ``"95/70"`` → ``(95.0, 70.0)``。"""
    parts = design_supply_return_C.strip().split("/")
    if len(parts) != 2:
        raise ValueError(f"非法设计供回水温度: {design_supply_return_C!r}")
    try:
        return float(parts[0]), float(parts[1])
    except ValueError:
        raise ValueError(f"非法设计供回水温度: {design_supply_return_C!r}") from None


def quality_adjust_curve(
    tn: float,
    tw_prime: float,
    b: float,
    dt_s: float,
    dt_j: float,
    connection: str,
) -> Callable[[float], float]:
    """质调节供水温度设定曲线 t_g(t_w)（§11 式 11-16/11-17，直接连接）。

    Parameters
    ----------
    tn : float
        室内设计温度 [°C]（tn_C）。
    tw_prime : float
        供暖室外计算温度 [°C]（城市级 xauat 设计参数）。
    b : float
        散热器指数（radiator_exp_b，缺省 0.3）。
    dt_s : float
        设计平均计算温差 Δt_s' = 0.5(t_g'+t_h'−2t_n) [°C]。
    dt_j : float
        设计供回水温差 Δt_j' = t_g'−t_h' [°C]。
    connection : str
        ``"direct"`` 直接连接；其他值（混水/间接）返回简化曲线（保守）。

    Returns
    -------
    callable
        ``t_g(t_w)``：给定室外温度返回质调节供水温度设定 [°C]。
    """
    def curve(t_w: float) -> float:
        if t_w <= tw_prime:
            qbar = 1.0
        elif t_w >= 5.0:
            qbar = 0.0
        else:
            qbar = (tn - t_w) / (tn - tw_prime)
        # 直接连接：τ1 = t_n + Δt_s'·Q̄^(1/(1+b)) + 0.5Δt_j'·Q̄  (式 11-16)
        return tn + dt_s * qbar ** (1.0 / (1.0 + b)) + 0.5 * dt_j * qbar

    if connection != "direct":
        # 混水/间接连接简化：从 (t_w', t_g') 到 (5, t_n) 线性插值（本期简化，
        # 二期用精确式 11-22/47）。t_g' = tn + dt_s + 0.5dt_j。
        tg_prime = tn + dt_s + 0.5 * dt_j

        def simplified(t_w: float) -> float:
            if t_w <= tw_prime:
                return tg_prime
            if t_w >= 5.0:
                return tn
            return tg_prime - (tg_prime - tn) * (t_w - tw_prime) / (5.0 - tw_prime)

        return simplified

    return curve


__all__ = [
    "occupancy_curve",
    "dhw_hourly_factor",
    "parse_design_temps",
    "quality_adjust_curve",
]
```

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/test_contracts/test_schedule.py -v`
Expected: 全部 PASS（含 seed 确定性、双峰、守恒、锚点测试）

- [ ] **Step 5: 检查 __all__ 同步**

contracts 顶层 `__init__.py` 的 `__all__` 追加 `"schedule"` 模块（若现有模式是模块级 re-export 则同步；若无则跳过）。

- [ ] **Step 6: lint + mypy + 提交**

Run: `uv run ruff check contracts/schedule.py tests/test_contracts/test_schedule.py && uv run mypy --strict contracts/schedule.py`
Expected: 无错误
Commit:
```bash
git add contracts/schedule.py contracts/__init__.py tests/test_contracts/test_schedule.py
git commit -m "feat(contracts): 时变需求曲线纯函数模块（occupancy/DHW/质调节，seed 确定性重建）"
```

---

## Task 2: contracts/sim_spec.py — BuildingSpec 新字段 + envelope_to_rc 逐栋优先

**Files:**
- Modify: `contracts/sim_spec.py:103-127`（BuildingSpec 字段）、`:252-326`（envelope_to_rc）
- Test: `tests/test_contracts/test_sim_spec_fields.py`（新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_contracts/test_sim_spec_fields.py
"""BuildingSpec 新字段 + envelope_to_rc 逐栋优先测试。"""
import pytest

from contracts.sim_spec import BuildingSpec, BUILDING_TYPE_DEFAULTS, envelope_to_rc


def _spec(**kw) -> BuildingSpec:
    base = dict(
        building_id="b1",
        floor_area_m2=1000.0,
        footprint_area_m2=250.0,
        height_m=12.0,
    )
    base.update(kw)
    return BuildingSpec(**base)


def test_new_fields_defaults():
    s = _spec()
    assert s.terminal_type == "radiator"
    assert s.design_supply_return_C == "95/70"
    assert s.radiator_exp_b == 0.3
    assert s.tn_C is None  # None 语义：不设值时回退类型默认
    assert s.tn_range_C == 2.0
    assert s.schedule_seed is None
    assert s.existing_or_planned == "existing"


def test_envelope_to_rc_uses_per_building_thermal_mass():
    # 逐栋 thermal_mass 优先于 THERMAL_MASS_BY_ERA 查表
    s = _spec(era="pre-1980", thermal_mass_kJ_per_m2K=50.0)
    p = envelope_to_rc(s)
    assert p.c_envelope == pytest.approx(50.0 * 1000.0 * 1000.0)  # kJ/m2K * m2 * 1000


def test_envelope_to_rc_uses_per_building_internal_gains():
    s = _spec(building_type="commercial", internal_gains_W_per_m2=8.0)
    p = envelope_to_rc(s)
    assert p.Q_int == pytest.approx(8.0 * 1000.0)


def test_envelope_to_rc_uses_per_building_setpoint():
    s = _spec(tn_C=22.0)
    p = envelope_to_rc(s)
    assert p.setpoint == pytest.approx(22.0)


def test_envelope_to_rc_fallback_to_tables():
    # 无新字段时回退既有查表行为（不回归）
    s = _spec(building_type="residential", era="2001-2015")
    p = envelope_to_rc(s)
    assert p.setpoint == pytest.approx(BUILDING_TYPE_DEFAULTS["residential"].setpoint_C)
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_contracts/test_sim_spec_fields.py -v`
Expected: FAIL（BuildingSpec 无 terminal_type 字段）

- [ ] **Step 3: 实现 BuildingSpec 新字段**

在 `contracts/sim_spec.py:103-127` 的 BuildingSpec 中，`centroid_lat` 之后追加：

```python
    # ---- 逐栋热工/末端/时段/水力学补充（2026-08-10 spec）----
    terminal_type: str = "radiator"                # radiator/cast_iron_radiator/steel_radiator/floor_heating/radiant_panel/warm_air/electric
    design_supply_return_C: str = "95/70"          # "95/70"、"85/60"、"75/50"、"45/35"
    radiator_exp_b: float = 0.3                    # 散热器指数 b（K=a·Δt^b）
    system_layout: str = "double_pipe"             # single_pipe/double_pipe、household/central
    radiant_reduction: float = 1.0                 # 辐射供暖修正 φ（地暖 0.8~0.9，其余 1.0）
    tn_C: float | None = None                      # 室内设计温度 [°C]；None→BUILDING_TYPE_DEFAULTS 回退
    tn_range_C: float = 2.0                        # 室温允许波动 [°C]（MPC 可调空间）
    thermal_mass_kJ_per_m2K: float | None = None   # 逐栋热容；None→THERMAL_MASS_BY_ERA 查表
    internal_gains_W_per_m2: float | None = None   # 逐栋内热；None→BUILDING_TYPE_DEFAULTS
    ventilation_ratio: float = 0.0                 # 通风新风负荷系数 Kt（公共 0.3~0.5）
    has_dhw: bool = True
    persons: int | None = None                     # 居住/使用人数（DHW 的 m 值）
    dhw_unit_L_per_person_day: float | None = None
    dhw_storage: bool = False                      # 有储水箱→平均小时量；无→最大小时量
    schedule_type: str = "residential_24h"
    schedule_seed: int | None = None               # None→类型级默认曲线（无扰动）
    connection_type: str = "direct"                # direct/water_ejector/mixing_pump/indirect
    indoor_pressure_drop_kPa: float = 15.0         # 室内系统压降需求（+10% 附加值后）
    design_flow_t_per_h: float | None = None       # 设计流量（热水 0.86Q/Δt；蒸汽 3.6Q/r）
    existing_or_planned: str = "existing"          # existing/planned
    metering_and_thermostat: bool = False          # 分户计量/温控阀（量调节可行性）
```

- [ ] **Step 4: 实现 envelope_to_rc 逐栋优先**

修改 `envelope_to_rc`（`contracts/sim_spec.py:277-325`）中热容、内热、设定温度三处：

```python
    # 热容：逐栋值优先，回退 THERMAL_MASS_BY_ERA 查表
    if b.thermal_mass_kJ_per_m2K is not None:
        mass = float(b.thermal_mass_kJ_per_m2K)
    else:
        mass = THERMAL_MASS_BY_ERA.get(b.era, THERMAL_MASS_BY_ERA[None])
    c_envelope = mass * b.floor_area_m2 * 1000.0  # kJ -> J
```

```python
    # 内热源：逐栋值优先，回退 BUILDING_TYPE_DEFAULTS
    if b.internal_gains_W_per_m2 is not None:
        Q_int = float(b.internal_gains_W_per_m2) * b.floor_area_m2
    else:
        Q_int = type_defaults.internal_gains_W_per_m2 * b.floor_area_m2
```

```python
    # 设定温度：逐栋 tn_C 优先（None 语义，20.0 是合法显式值），回退类型默认
    setpoint = float(b.tn_C) if b.tn_C is not None else type_defaults.setpoint_C
    Q_design = (g_env + g_inf) * (setpoint - _T_OUTDOOR_DESIGN)
    dT_design = _T_SUPPLY_DESIGN - setpoint
    emitter_UA = Q_design / dT_design if dT_design > 0 else max(Q_design, 0.0)
    m_dot_cp = emitter_UA * _M_DOT_CP_FACTOR
```

并在 `RCParams(...)` 返回值中把 `setpoint=type_defaults.setpoint_C` 改为 `setpoint=setpoint`。

- [ ] **Step 5: 运行测试确认通过**

Run: `uv run pytest tests/test_contracts/test_sim_spec_fields.py tests/test_thermasim/ -v`
Expected: 新测试 PASS；thermasim 既有测试无回归（envelope_to_rc 行为对无新字段的输入不变——`tn_C=None` 默认回退类型默认，residential 得到 20.0，等价旧行为；industrial 无显式值时回退 16.0）

- [ ] **Step 6: lint + mypy + 提交**

```bash
uv run ruff check contracts/ tests/test_contracts/ && uv run mypy --strict contracts/
git add contracts/sim_spec.py tests/test_contracts/test_sim_spec_fields.py
git commit -m "feat(contracts): BuildingSpec 逐栋热工字段 + envelope_to_rc 逐栋优先（回退兼容）"
```

---

## Task 3: composer/constants.py — 类型级参数表

**Files:**
- Modify: `composer/constants.py`（追加常量表）
- Test: `tests/composer/test_building_factory_thermal.py`（新建，本 Task 只写表结构测试）

- [ ] **Step 1: 写失败测试**

```python
# tests/composer/test_building_factory_thermal.py
"""building_factory 逐栋热工参数生成测试（Task 3 先验表结构）。"""
import pytest

from composer.constants import (
    AREA_PER_PERSON_M2,
    DHW_UNIT_RANGES_L_PER_PERSON_DAY,
    ERA_TO_ENERGY_LEVEL,
    QF_BY_TYPE_W_PER_M2,
    SCHEDULE_TYPE_BY_BUILDING_TYPE,
    TERMINAL_DEFAULTS,
)


def test_qf_table_has_all_types_and_levels():
    for btype in ("residential", "commercial", "industrial", "public"):
        assert btype in QF_BY_TYPE_W_PER_M2
        for level in ("no_retrofit", "step2", "step3"):
            assert level in QF_BY_TYPE_W_PER_M2[btype]


def test_era_to_energy_level_mapping():
    assert ERA_TO_ENERGY_LEVEL["pre-1980"] == "no_retrofit"
    assert ERA_TO_ENERGY_LEVEL["1980-2000"] == "step2"
    assert ERA_TO_ENERGY_LEVEL["2001-2015"] == "step3"
    assert ERA_TO_ENERGY_LEVEL["post-2015"] == "step3"


def test_schedule_mapping_covers_all_types():
    for btype in ("residential", "commercial", "industrial", "public"):
        assert btype in SCHEDULE_TYPE_BY_BUILDING_TYPE


def test_terminal_defaults_structure():
    for term, cfg in TERMINAL_DEFAULTS.items():
        assert "supply_return_C" in cfg and "b" in cfg and "radiant_reduction" in cfg


def test_dhw_ranges_cover_types():
    for btype in ("residential", "commercial", "industrial", "public"):
        assert btype in DHW_UNIT_RANGES_L_PER_PERSON_DAY


def test_area_per_person_positive():
    for btype in ("residential", "commercial", "industrial", "public"):
        assert AREA_PER_PERSON_M2[btype] > 0.0
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/composer/test_building_factory_thermal.py -v`
Expected: FAIL（ImportError: cannot import name 'QF_BY_TYPE_W_PER_M2'）

- [ ] **Step 3: 实现常量表**

追加到 `composer/constants.py` 末尾（在 GB50736_TABLE 构建之后）：

```python
# ============================================================================
# 逐栋热工参数补充（2026-08-10 spec）—— 类型级查表
# ============================================================================

# era → 节能等级（附录 6-1 三档）
ERA_TO_ENERGY_LEVEL: dict[str, str] = {
    "pre-1980": "no_retrofit",
    "1980-2000": "step2",
    "2001-2015": "step3",
    "post-2015": "step3",
}

# 供暖面积热指标 qf [W/m²]（《城镇供热管网设计标准》CJJ34 附录 6-1，取区间中值；
# 已含 ~5% 管网热损失，zone 聚合不重复加）。工业无表，按学校办公近似。
QF_BY_TYPE_W_PER_M2: dict[str, dict[str, float]] = {
    "residential": {"no_retrofit": 61.0, "step2": 42.5, "step3": 35.0},
    "commercial": {"no_retrofit": 72.5, "step2": 62.5, "step3": 57.5},  # 商店
    "public": {"no_retrofit": 72.5, "step2": 62.5, "step3": 55.0},      # 医院/幼托
    "industrial": {"no_retrofit": 70.0, "step2": 60.0, "step3": 52.5},  # 按学校办公近似
}

# 末端类型默认配置（§2-3 章）：supply_return_C 按节能等级演进（95/70→85/60→75/50）
TERMINAL_DEFAULTS: dict[str, dict[str, object]] = {
    "radiator": {
        "supply_return_C": "95/70",
        "supply_return_by_era": {
            "no_retrofit": "95/70", "step2": "85/60", "step3": "75/50",
        },
        "b": 0.3,
        "radiant_reduction": 1.0,
    },
    "floor_heating": {
        "supply_return_C": "45/35",
        "supply_return_by_era": {
            "no_retrofit": "45/35", "step2": "45/35", "step3": "45/35",
        },
        "b": 0.0,  # 地暖散热量按温差线性近似（非幂律）
        "radiant_reduction": 0.85,
    },
    "radiant_panel": {
        "supply_return_C": "85/60",
        "supply_return_by_era": {
            "no_retrofit": "85/60", "step2": "85/60", "step3": "85/60",
        },
        "b": 0.0,
        "radiant_reduction": 0.85,
    },
    "warm_air": {
        "supply_return_C": "95/70",
        "supply_return_by_era": {
            "no_retrofit": "95/70", "step2": "95/70", "step3": "95/70",
        },
        "b": 0.0,
        "radiant_reduction": 1.0,
    },
    "electric": {
        "supply_return_C": "45/35",
        "supply_return_by_era": {
            "no_retrofit": "45/35", "step2": "45/35", "step3": "45/35",
        },
        "b": 0.0,
        "radiant_reduction": 1.0,
    },
}

# 末端类型默认概率（按建筑类型）：住宅→散热器 0.6 / 地暖 0.4（2010 后新建地暖为主）
TERMINAL_TYPE_WEIGHTS: dict[str, dict[str, float]] = {
    "residential": {"radiator": 0.55, "floor_heating": 0.45},
    "commercial": {"radiator": 0.35, "floor_heating": 0.25, "warm_air": 0.40},
    "public": {"radiator": 0.45, "floor_heating": 0.20, "warm_air": 0.35},
    "industrial": {"warm_air": 0.60, "radiant_panel": 0.25, "radiator": 0.15},
}

# 人均建筑面积 [m²/人]（§6.1 m 值；住宅 ~32、办公 ~10、商业 ~15、公共 ~20）
AREA_PER_PERSON_M2: dict[str, float] = {
    "residential": 32.0,
    "commercial": 15.0,
    "industrial": 25.0,
    "public": 20.0,
}

# 热水用水定额区间 [L/(人·d)]（附录 6-2，取类型区间）
DHW_UNIT_RANGES_L_PER_PERSON_DAY: dict[str, tuple[float, float]] = {
    "residential": (40.0, 80.0),
    "commercial": (5.0, 12.0),    # 餐饮/商店
    "industrial": (0.0, 0.0),     # 工业 has_dhw=False，占位
    "public": (10.0, 60.0),       # 办公 5~10 / 医院 60~130 / 学校宿舍 40~100
}

# building_type → schedule_type 映射（public 按提示标签细分，见 building_factory）
SCHEDULE_TYPE_BY_BUILDING_TYPE: dict[str, str] = {
    "residential": "residential_24h",
    "commercial": "commercial",
    "industrial": "industrial_shift",
    "public": "public_24h",
}

# public 建筑的提示标签细分（OSM amenity）
AMENITY_TO_SCHEDULE: dict[str, str] = {
    "school": "school",
    "college": "school",
    "university": "school",
    "office": "office",
    "government": "office",
    "townhall": "office",
}
```

`__init__.py` 的 `__all__` 同步追加新常量名。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/composer/test_building_factory_thermal.py -v`
Expected: 全部 PASS

- [ ] **Step 5: 提交**

```bash
uv run ruff check composer/constants.py tests/composer/test_building_factory_thermal.py
git add composer/constants.py tests/composer/test_building_factory_thermal.py
git commit -m "feat(composer): 类型级热工参数表（qf 分类型/末端默认/人均面积/DHW 定额/schedule 映射）"
```

---

## Task 4: building_factory.py — 生成新列

**Files:**
- Modify: `composer/building_factory.py`（`generate_buildings` Step 4 之后、HEATED FRACTION 之前追加 Step 6）
- Test: `tests/composer/test_building_factory_thermal.py`（扩展）

- [ ] **Step 1: 写失败测试（追加到已有测试文件）**

```python
def test_generate_buildings_has_new_columns(monkeypatch):
    """真实小样本走 generate_buildings：新列齐全、值域合理。"""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import Polygon

    from composer.building_factory import generate_buildings

    poly = Polygon([(108.9, 34.2), (108.91, 34.2), (108.91, 34.21), (108.9, 34.21)])
    gdf = gpd.GeoDataFrame(
        {
            "osm_id": [1],
            "centroid_lon": [108.905],
            "centroid_lat": [34.205],
            "footprint_area_m2": [250.0],
            "geometry": [poly],
        },
        crs="EPSG:4326",
    )
    landuse = gpd.GeoDataFrame(
        {
            "landuse": ["residential"],
            "geometry": [poly.buffer(0.01)],
        },
        crs="EPSG:4326",
    )
    from composer.demography import extract_demographics  # 已有 CNKI 读取

    demog = extract_demographics("西安")
    rng = np.random.default_rng(42)
    out = generate_buildings(gdf, landuse, demog, "2", rng)

    new_cols = [
        "terminal_type", "design_supply_return_C", "radiator_exp_b", "system_layout",
        "radiant_reduction", "tn_C", "tn_range_C", "thermal_mass_kJ_per_m2K",
        "internal_gains_W_per_m2", "ventilation_ratio", "has_dhw", "persons",
        "dhw_unit_L_per_person_day", "dhw_storage", "schedule_type", "schedule_seed",
        "connection_type", "indoor_pressure_drop_kPa", "design_flow_t_per_h",
        "existing_or_planned", "metering_and_thermostat",
    ]
    for col in new_cols:
        assert col in out.columns, f"missing column: {col}"

    row = out.iloc[0]
    assert 16.0 <= row["tn_C"] <= 24.0
    assert row["persons"] >= 1
    assert row["schedule_seed"] is not None
    assert row["existing_or_planned"] in ("existing", "planned")


def test_thermal_mass_range():
    """thermal_mass 落在物理合理区间（住宅 80~150 kJ/m²K 量级）。"""
    import geopandas as gpd
    import numpy as np
    from shapely.geometry import Polygon

    from composer.building_factory import generate_buildings
    from composer.demography import extract_demographics

    poly = Polygon([(108.9, 34.2), (108.91, 34.2), (108.91, 34.21), (108.9, 34.21)])
    gdf = gpd.GeoDataFrame(
        {"osm_id": [1, 2], "centroid_lon": [108.905, 108.906],
         "centroid_lat": [34.205, 34.206], "footprint_area_m2": [250.0, 300.0],
         "geometry": [poly, poly]}, crs="EPSG:4326")
    landuse = gpd.GeoDataFrame({"landuse": ["residential"],
                                "geometry": [poly.buffer(0.01)]}, crs="EPSG:4326")
    out = generate_buildings(gdf, landuse, extract_demographics("西安"), "2",
                             np.random.default_rng(7))
    vals = out["thermal_mass_kJ_per_m2K"].to_numpy(dtype=float)
    assert np.all(vals >= 30.0) and np.all(vals <= 250.0)
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/composer/test_building_factory_thermal.py::test_generate_buildings_has_new_columns -v`
Expected: FAIL（AssertionError: missing column）

- [ ] **Step 3: 实现生成逻辑**

在 `generate_buildings` 中"HEATED FRACTION"段落之前插入 **Step 6 — BUILDING_THERMAL_ATTRS**（全向量化，追加 rng 调用——既有字段噪声值会因 rng 顺序变化而改变，属预期，见 spec §5）：

```python
    # ========================================================================
    # Step 6 — BUILDING_THERMAL_ATTRS（2026-08-10 spec）
    # 静态参数存值；时变曲线存 seed。全向量化；追加 rng 调用属预期
    # （同 seed 下既有字段噪声值会改变——spec §5 已声明）。
    # ========================================================================
    total_n = len(building_types)
    bt_arr = np.array(building_types, dtype=str)
    era_arr_np = np.array(eras, dtype=str)

    # ---- 6a. 末端类型（按建筑类型加权采样）-------------------------------
    terminal_types: list[str] = []
    design_temps: list[str] = []
    radiator_bs: list[float] = []
    radiant_reductions: list[float] = []
    energy_levels: list[str] = []
    for bt in _types:
        mask = bt_arr == bt
        n_mask = int(mask.sum())
        if n_mask == 0:
            continue
        weights = TERMINAL_TYPE_WEIGHTS[bt]
        t_list = list(weights.keys())
        t_probs = np.array([weights[t] for t in t_list], dtype=float)
        t_probs /= t_probs.sum()
        chosen = rng.choice(t_list, size=n_mask, p=t_probs)
        era_sub = era_arr_np[mask]
        for i, (t, e) in enumerate(zip(chosen, era_sub, strict=True)):
            cfg = TERMINAL_DEFAULTS[t]
            level = ERA_TO_ENERGY_LEVEL.get(str(e), "no_retrofit")
            energy_levels.append(level)
            by_era = cfg["supply_return_by_era"]
            design_temps.append(str(by_era[level]))
            radiator_bs.append(float(cfg["b"]))
            radiant_reductions.append(float(cfg["radiant_reduction"]))
            terminal_types.append(str(t))

    # ---- 6b. 室内设计温度（严寒寒冷 18~24 / 夏热冬冷 16~22，类型级 + 微扰）----
    tn_base: dict[str, float] = {
        "residential": 20.0, "commercial": 20.0, "public": 20.0, "industrial": 16.0,
    }
    tn_vals = np.array([tn_base[bt] for bt in building_types], dtype=float)
    tn_vals = tn_vals + rng.uniform(-0.5, 0.5, size=total_n)
    tn_vals = np.clip(tn_vals, 16.0, 24.0)

    # ---- 6c. 热容（类型×年代查表 + ±10%）与内热（类型级 + ±15%）----
    mass_base: dict[str, float] = {
        "residential": 100.0, "commercial": 80.0, "public": 80.0, "industrial": 120.0,
    }
    era_mass_factor: dict[str, float] = {
        "pre-1980": 1.25, "1980-2000": 1.10, "2001-2015": 1.0, "post-2015": 0.85,
    }
    thermal_mass_vals = np.array(
        [mass_base[bt] * era_mass_factor.get(str(e), 1.0) * rng.uniform(0.9, 1.1)
         for bt, e in zip(building_types, eras, strict=True)],
        dtype=float,
    )
    internal_gains_vals = np.array(
        [gains_base[bt] * rng.uniform(0.85, 1.15)
         for bt in building_types],
        dtype=float,
    )
    # gains_base 类型级基准（§1.1 自由热：住宅 3~4、办公/公共 8~12、商业 10~15、工业 20~30）
    gains_base: dict[str, float] = {
        "residential": 3.5, "commercial": 12.0, "public": 10.0, "industrial": 25.0,
    }

    # ---- 6d. 通风系数（公共 0.3~0.5；住宅/工业 0）----
    vent_vals = np.zeros(total_n, dtype=float)
    vent_mask = (bt_arr == "public") | (bt_arr == "commercial")
    vent_vals[vent_mask] = rng.uniform(0.3, 0.5, size=int(vent_mask.sum()))

    # ---- 6e. 热水供应（§6.1 式 6-5 + 附录 6-2）----
    has_dhw_vals = bt_arr != "industrial"
    persons_vals: list[int] = []
    dhw_unit_vals: list[float] = []
    dhw_storage_vals: list[bool] = []
    for i in range(total_n):
        bt = building_types[i]
        persons_vals.append(
            max(1, int(floor_area_list[i] / AREA_PER_PERSON_M2[bt]))
        )
        lo, hi = DHW_UNIT_RANGES_L_PER_PERSON_DAY[bt]
        dhw_unit_vals.append(float(rng.uniform(lo, hi)) if has_dhw_vals[i] else 0.0)
        dhw_storage_vals.append(bool(rng.random() < 0.3))  # 30% 有储水箱

    # ---- 6f. 时段需求（schedule_type + seed）----
    schedule_types: list[str] = []
    schedule_seeds: list[int] = []
    for i in range(total_n):
        bt = building_types[i]
        st = SCHEDULE_TYPE_BY_BUILDING_TYPE[bt]
        if bt == "public":
            # 按 OSM amenity 提示标签细分（school/office/其余 public_24h）
            hint = buildings_gdf.iloc[i].get("amenity") if i < n_osm else None
            if isinstance(hint, str):
                st = AMENITY_TO_SCHEDULE.get(hint.strip().lower(), st)
        schedule_types.append(st)
        schedule_seeds.append(int(rng.integers(0, 2**31)))

    # ---- 6g. 水力学入口（§4/9-10 章）----
    connection_types: list[str] = []
    pressure_drops: list[float] = []
    design_flows: list[float] = []
    for i in range(total_n):
        bt = building_types[i]
        era_lvl = ERA_TO_ENERGY_LEVEL.get(str(eras[i]), "no_retrofit")
        # 连接方式：地暖/低温水 → 混水或间接；高承压末端 → 直接
        if terminal_types[i] == "floor_heating":
            conn = rng.choice(["mixing_pump", "indirect"], p=[0.6, 0.4])
        elif bt == "industrial":
            conn = "direct"
        else:
            conn = rng.choice(["direct", "water_ejector"], p=[0.7, 0.3])
        connection_types.append(conn)
        # 室内压降：传统 10~20 / 分户 20~50 kPa + 10% 附加值
        base_drop = rng.uniform(10.0, 20.0) if conn != "indirect" else rng.uniform(20.0, 50.0)
        pressure_drops.append(base_drop * 1.10)
        # 设计流量：热水 =0.86·Q/Δt（Q 用 qf 面积热指标估算设计热负荷）
        qf = QF_BY_TYPE_W_PER_M2[bt][era_lvl]
        q_design_kw = qf * floor_area_list[i] / 1000.0
        tg, th = parse_design_temps(design_temps[i])
        design_flows.append(0.86 * q_design_kw / (tg - th))

    # ---- 6h. 场景/策略标志 ----
    existing_vals: list[str] = [
        "existing" if src in ("gba", "osm", "osm_transfer") else "planned"
        for src in source_list
    ]
    metering_vals: list[bool] = [
        bool(rng.random() < 0.4) for _ in range(total_n)  # 40% 已分户计量/温控改造
    ]
```

注意：`gains_base` 在 6c 中先于使用处定义会 NameError——**实际实现时把 `gains_base` 定义移到 6c 段首**（与 tn_base 同层）。

- [ ] **Step 4: 把新列并入 data dict**

在 `generate_buildings` 的 data dict（`building_factory.py:895-920`）追加：

```python
        # ---- 2026-08-10 spec 新增列 ----
        "terminal_type": terminal_types,
        "design_supply_return_C": design_temps,
        "radiator_exp_b": radiator_bs,
        "system_layout": ["double_pipe"] * total_n,
        "radiant_reduction": radiant_reductions,
        "tn_C": tn_vals.tolist(),
        "tn_range_C": [2.0] * total_n,
        "thermal_mass_kJ_per_m2K": thermal_mass_vals.tolist(),
        "internal_gains_W_per_m2": internal_gains_vals.tolist(),
        "ventilation_ratio": vent_vals.tolist(),
        "has_dhw": has_dhw_vals.tolist(),
        "persons": persons_vals,
        "dhw_unit_L_per_person_day": dhw_unit_vals,
        "dhw_storage": dhw_storage_vals,
        "schedule_type": schedule_types,
        "schedule_seed": schedule_seeds,
        "connection_type": connection_types,
        "indoor_pressure_drop_kPa": pressure_drops,
        "design_flow_t_per_h": design_flows,
        "existing_or_planned": existing_vals,
        "metering_and_thermostat": metering_vals,
```

（注意 `building_id`/`building_type` 等键用 `total_n` 长度；若 6a 的 `terminal_types` 循环在 `_types` 顺序上漏了行（n_mask=0 时 continue 会导致列表长度不足），须改为按行索引填充——实现时逐行 `for i in range(total_n)` 重写 6a，保证列表长度恒为 total_n。）

- [ ] **Step 5: 运行测试确认通过**

Run: `uv run pytest tests/composer/test_building_factory_thermal.py -v`
Expected: 全部 PASS

- [ ] **Step 6: 跑 composer 既有测试防回归**

Run: `uv run pytest tests/composer/ -v`
Expected: 既有测试通过（`test_matrix_writer.py`、`test_validation.py` 等不因新列受影响；若 `test_config_consistency.py` 校验列集合，同步更新）

- [ ] **Step 7: 提交**

```bash
uv run ruff check composer/building_factory.py tests/composer/
git add composer/building_factory.py tests/composer/test_building_factory_thermal.py
git commit -m "feat(composer): building_factory 生成 21 项逐栋热工/末端/时段/水力学参数"
```

---

## Task 5: gpkg_writer.py — 列集扩展 + 类型/年代修复

**Files:**
- Modify: `composer/gpkg_writer.py:19-35`（`_BUILDING_COLUMNS_FRONTEND`）
- Test: `tests/composer/test_gpkg_writer.py`（若不存在则新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/composer/test_gpkg_writer.py
"""gpkg 输出列集测试（2026-08-10 spec）。"""
import geopandas as gpd
import numpy as np

from composer.gpkg_writer import write_spatial


def _mk_buildings() -> gpd.GeoDataFrame:
    n = 2
    return gpd.GeoDataFrame(
        {
            "building_id": list(range(n)),
            "building_type": ["residential"] * n,
            "era": ["2001-2015"] * n,
            "climate_zone": ["2"] * n,
            "terminal_type": ["radiator"] * n,
            "design_supply_return_C": ["85/60"] * n,
            "schedule_seed": [42, 43],
            "U_wall_W_per_m2K": [0.5] * n,
            "U_roof_W_per_m2K": [0.4] * n,
            "SHGC": [0.5] * n,
            "ACH": [0.6] * n,
            "floor_area_m2": [1000.0] * n,
            "zone_id": [0, 1],
            "is_heated": [True] * n,
        },
        geometry=gpd.points_from_xy([108.9, 108.91], [34.2, 34.21]),
        crs="EPSG:4326",
    )


def test_write_spatial_includes_thermal_columns(tmp_path):
    gpkg = write_spatial(
        str(tmp_path), "test_city", _mk_buildings(),
        gpd.GeoDataFrame({"highway": ["residential"]}, geometry=gpd.points_from_xy([108.9], [34.2]), crs="EPSG:4326"),
        gpd.GeoDataFrame({"landuse": ["residential"]}, geometry=gpd.points_from_xy([108.9], [34.2]), crs="EPSG:4326"),
    )
    import pyogrio
    df = pyogrio.read_dataframe(gpkg, layer="buildings")
    assert "terminal_type" in df.columns
    assert "U_roof_W_per_m2K" in df.columns
    assert "schedule_seed" in df.columns
    assert "building_type" in df.columns      # 修复：类型列落盘
    assert "era" in df.columns                # 修复：年代列落盘
    assert "climate_zone" in df.columns       # 修复：气候区列落盘
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/composer/test_gpkg_writer.py -v`
Expected: FAIL（terminal_type 列缺失）

- [ ] **Step 3: 扩展列集**

`_BUILDING_COLUMNS_FRONTEND` 追加（含修复三列）：

```python
    # 2026-08-10 spec：逐栋热工/末端/时段/水力学参数（Tier 1 全量）
    "terminal_type",
    "design_supply_return_C",
    "radiator_exp_b",
    "system_layout",
    "radiant_reduction",
    "tn_C",
    "tn_range_C",
    "thermal_mass_kJ_per_m2K",
    "internal_gains_W_per_m2",
    "ventilation_ratio",
    "has_dhw",
    "persons",
    "dhw_unit_L_per_person_day",
    "dhw_storage",
    "schedule_type",
    "schedule_seed",
    "connection_type",
    "indoor_pressure_drop_kPa",
    "design_flow_t_per_h",
    "existing_or_planned",
    "metering_and_thermostat",
    # 修复：thermasim bridge 需要的类型/年代/气候区列（此前缺失 → 仿真吃默认值）
    "building_type",
    "era",
    "climate_zone",
```

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/composer/test_gpkg_writer.py -v`
Expected: 全部 PASS

- [ ] **Step 5: 提交**

```bash
git add composer/gpkg_writer.py tests/composer/test_gpkg_writer.py
git commit -m "feat(composer): gpkg 落盘 24 新列 + building_type/era/climate_zone 修复列"
```

---

## Task 6: pipeline + meta_writer — building_stats 区块（优化层预备）

**Files:**
- Modify: `composer/pipeline.py`（新增 `_compute_building_stats`，在 compose 主流程调用）
- Modify: `composer/meta_writer.py`（`write_meta` 增加 `building_stats` 可选参数）
- Test: `tests/composer/test_building_stats.py`（新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/composer/test_building_stats.py
"""zone 级 building_stats 聚合测试。"""
import numpy as np
import pandas as pd

from composer.pipeline import _compute_building_stats


def _mk_df() -> pd.DataFrame:
    n = 4
    return pd.DataFrame({
        "zone_id": [0, 0, 1, 1],
        "building_type": ["residential", "residential", "commercial", "commercial"],
        "era": ["pre-1980", "2001-2015", "pre-1980", "2001-2015"],
        "floor_area_m2": [1000.0, 1000.0, 1000.0, 1000.0],
        "is_heated": [True, True, True, True],
        "persons": [31, 31, 66, 66],
        "dhw_unit_L_per_person_day": [60.0, 60.0, 8.0, 8.0],
        "has_dhw": [True, True, True, True],
    })


def test_building_stats_structure():
    stats = _compute_building_stats(_mk_df(), climate_zone="2")
    for zid in ("zone_0", "zone_1"):
        assert zid in stats["design_heat_load_kW"]
        assert zid in stats["dhw_avg_load_kW"]
        assert zid in stats["persons"]
        assert zid in stats["heated_floor_area_m2"]
        assert zid in stats["simultaneity_factor_kr"]


def test_design_heat_load_matches_qf_table():
    from composer.constants import QF_BY_TYPE_W_PER_M2
    stats = _compute_building_stats(_mk_df(), climate_zone="2")
    # zone_0: 两栋住宅 1000 m²，pre-1980→61 W/m²，2001-2015→35 W/m²
    expected = (61.0 + 35.0)  # kW
    assert stats["design_heat_load_kW"]["zone_0"] == np.isclose(
        stats["design_heat_load_kW"]["zone_0"], expected)


def test_dhw_avg_load_formula():
    """dhw_avg = Σ 0.001163·m·v·(tr−tl)/T（tr=60，tl=5，T=24）。"""
    stats = _compute_building_stats(_mk_df(), climate_zone="2")
    # 住宅 31 人 × 60 L × (60−5) × 0.001163 / 24 = 4.97 kW/栋
    per_building = 0.001163 * 31 * 60 * 55 / 24
    assert stats["dhw_avg_load_kW"]["zone_0"] == np.isclose(
        stats["dhw_avg_load_kW"]["zone_0"], per_building * 2)
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/composer/test_building_stats.py -v`
Expected: FAIL（ImportError: cannot import name '_compute_building_stats'）

- [ ] **Step 3: 实现 _compute_building_stats（pipeline.py）**

在 `pipeline.py` 的 `_write_matrices` 附近新增：

```python
def _compute_building_stats(
    buildings: pd.DataFrame,
    climate_zone: str,
    *,
    dhw_tr_C: float = 60.0,
    dhw_tl_winter_C: float = 5.0,
) -> dict[str, dict[str, float]]:
    """按 zone 聚合静态热指标（优化层预备：meta.json building_stats）。

    口径（spec §4.3）：
    - design_heat_load_kW = Σ floor_area × qf(building_type, era 节能等级) / 1000
      （qf 已含 5% 管网损失，不重复加；取附录 6-1 区间中值）
    - dhw_avg_load_kW = Σ 0.001163·persons·dhw_unit·(tr−tl)/T（T=24h 住宅）
    - simultaneity_factor_kr：按 zone 总人数对附录 6-4 住宅表插值
    """
    from composer.constants import (
        ERA_TO_ENERGY_LEVEL,
        QF_BY_TYPE_W_PER_M2,
    )

    # 附录 6-4 住宅小时变化系数表（人数 → kr）
    KR_TABLE: list[tuple[float, float]] = [
        (100.0, 5.12), (150.0, 4.49), (200.0, 4.13), (250.0, 3.88),
        (300.0, 3.70), (500.0, 3.28), (1000.0, 2.86), (3000.0, 2.48),
        (6000.0, 2.34),
    ]

    def kr_for(persons: float) -> float:
        if persons <= KR_TABLE[0][0]:
            return KR_TABLE[0][1]
        for (m1, k1), (m2, k2) in zip(KR_TABLE, KR_TABLE[1:]):
            if m1 < persons <= m2:
                t = (persons - m1) / (m2 - m1)
                return k1 + t * (k2 - k1)
        return KR_TABLE[-1][1]

    stats: dict[str, dict[str, float]] = {
        "design_heat_load_kW": {},
        "dhw_avg_load_kW": {},
        "persons": {},
        "heated_floor_area_m2": {},
        "simultaneity_factor_kr": {},
    }
    heated = buildings[buildings["is_heated"]].copy()
    if len(heated) == 0:
        return stats

    qf_vals = []
    for _, row in heated.iterrows():
        level = ERA_TO_ENERGY_LEVEL.get(str(row["era"]), "no_retrofit")
        qf_vals.append(QF_BY_TYPE_W_PER_M2[str(row["building_type"])][level])
    qf_arr = np.asarray(qf_vals, dtype=float)
    floor_arr = heated["floor_area_m2"].to_numpy(dtype=float)
    zone_ids = heated["zone_id"].astype(str).to_numpy()

    for zid in sorted(set(zone_ids)):
        key = f"zone_{zid}"
        m = zone_ids == zid
        floor_z = floor_arr[m]
        qf_z = qf_arr[m]
        stats["design_heat_load_kW"][key] = round(
            float(np.sum(qf_z * floor_z) / 1000.0), 2
        )
        stats["heated_floor_area_m2"][key] = round(float(np.sum(floor_z)), 2)

        sub = heated[m]
        persons = sub["persons"].astype(float).sum()
        stats["persons"][key] = round(float(persons), 0)
        stats["simultaneity_factor_kr"][key] = round(kr_for(persons), 3)

        # DHW 平均小时负荷（有 DHW 的建筑；T=24h）
        dhw_rows = sub[sub["has_dhw"]]
        if len(dhw_rows) > 0:
            per = (
                dhw_rows["persons"].astype(float)
                * dhw_rows["dhw_unit_L_per_person_day"].astype(float)
                * (dhw_tr_C - dhw_tl_winter_C)
                * 0.001163
                / 24.0
            )
            stats["dhw_avg_load_kW"][key] = round(float(per.sum()), 3)
        else:
            stats["dhw_avg_load_kW"][key] = 0.0

    return stats
```

在 compose 主流程 `write_meta(...)` 调用处传入：

```python
    building_stats = _compute_building_stats(buildings, climate_zone)
    write_meta(
        out_dir, city,
        demographics=demog, weather=weather, prices=prices,
        zone_stats=zone_stats, system_params=system_params,
        building_stats=building_stats,
    )
```

（按现有调用签名核对：`meta_writer.write_meta` 已接受可选 `zone_stats`/`system_params`；`building_stats` 加同名可选参数。）

- [ ] **Step 4: meta_writer 增加 building_stats 可选块**

`write_meta` 签名加 `building_stats: dict[str, dict[str, float]] | None = None`，函数尾追加：

```python
    if building_stats:
        meta["building_stats"] = building_stats
```

- [ ] **Step 5: 运行测试确认通过**

Run: `uv run pytest tests/composer/test_building_stats.py -v`
Expected: 全部 PASS（dhw 公式核对：0.001163×31×60×55/24 ≈ 4.97 kW/栋 ×2 ≈ 9.93）

- [ ] **Step 6: contracts 装配（优化层预备，只装配不消费）**

在 `contracts/scenario.py` 的 ScenarioModel（或对应配置块）增加（Pydantic）：

```python
class BuildingStats(BaseModel):
    """zone 级静态热指标（composer meta.json building_stats，LP 预备）。"""

    design_heat_load_kW: dict[str, float] = Field(default_factory=dict)
    dhw_avg_load_kW: dict[str, float] = Field(default_factory=dict)
    persons: dict[str, float] = Field(default_factory=dict)
    heated_floor_area_m2: dict[str, float] = Field(default_factory=dict)
    simultaneity_factor_kr: dict[str, float] = Field(default_factory=dict)
```

ScenarioModel 增加 `building_stats: BuildingStats | None = None` 字段（无默认值变更不影响既有场景 JSON）。`contracts/__init__.py` 的 `__all__` 同步。

- [ ] **Step 7: 提交**

```bash
uv run ruff check composer/ contracts/
git add composer/pipeline.py composer/meta_writer.py contracts/scenario.py \
       tests/composer/test_building_stats.py
git commit -m "feat(composer): meta building_stats zone 聚合（qf 分类型/DHW/kr，优化层预备）"
```

---

## Task 7: validation.py — 新参数范围校验

**Files:**
- Modify: `composer/validation.py`（追加校验）
- Test: `tests/composer/test_validation.py`（扩展）

- [ ] **Step 1: 写失败测试（追加）**

```python
def test_validate_thermal_params_ranges():
    """新参数范围校验：越界报错。"""
    import geopandas as gpd
    from composer.validation import validate

    bad = gpd.GeoDataFrame(
        {
            "building_id": [0],
            "tn_C": [9.0],               # < 16 越界
            "thermal_mass_kJ_per_m2K": [500.0],  # > 250 越界
            "occupancy_max": [1.2],      # > 1.0 越界（由 schedule 重建曲线校验）
        },
        geometry=gpd.points_from_xy([108.9], [34.2]),
        crs="EPSG:4326",
    )
    # validate 返回 (ok, errors)；期望 ok=False
    ok, errors = validate(bad, gpd.GeoDataFrame(), gpd.GeoDataFrame())
    assert ok is False
```

（若 `validate` 的现有签名不同，按 `composer/validation.py` 实际签名调整；重点是"越界参数必须报错"。）

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/composer/test_validation.py::test_validate_thermal_params_ranges -v`
Expected: FAIL（未实现）

- [ ] **Step 3: 实现校验**

在 `validation.py` 追加范围表并接入主校验：

```python
_THERMAL_RANGES: dict[str, tuple[float, float]] = {
    "tn_C": (16.0, 24.0),
    "thermal_mass_kJ_per_m2K": (30.0, 250.0),
    "internal_gains_W_per_m2": (0.0, 50.0),
    "ventilation_ratio": (0.0, 0.6),
    "dhw_unit_L_per_person_day": (0.0, 200.0),
    "indoor_pressure_drop_kPa": (5.0, 80.0),
    "radiator_exp_b": (0.0, 0.5),
}

_THERMAL_ENUMS: dict[str, set[str]] = {
    "terminal_type": {"radiator", "floor_heating", "radiant_panel", "warm_air", "electric"},
    "schedule_type": {"residential_24h", "office", "commercial", "school",
                      "industrial_shift", "public_24h"},
    "connection_type": {"direct", "water_ejector", "mixing_pump", "indirect"},
    "existing_or_planned": {"existing", "planned"},
}
```

在既有校验函数中对 buildings GeoDataFrame 逐列检查：数值列越界或枚举列非法 → 收集 error；`persons < 1` 或 `schedule_seed < 0` 也报错。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/composer/test_validation.py -v`
Expected: 全部 PASS

- [ ] **Step 5: 提交**

```bash
uv run ruff check composer/validation.py
git add composer/validation.py tests/composer/test_validation.py
git commit -m "feat(composer): validation 扩展新参数范围/枚举校验"
```

---

## Task 8: thermasim composer_bridge.py — 新列映射

**Files:**
- Modify: `thermasim/data/composer_bridge.py:25-59`
- Test: `tests/test_thermasim/test_composer_bridge.py`（扩展）

- [ ] **Step 1: 写失败测试（追加）**

```python
def test_bridge_maps_thermal_columns():
    """gpkg 新列 → BuildingSpec 字段映射。"""
    import pandas as pd
    from thermasim.data.composer_bridge import load_buildings_from_gpkg

    df = pd.DataFrame(
        {
            "building_id": [1],
            "building_type": ["residential"],
            "era": ["2001-2015"],
            "climate_zone": ["2"],
            "floor_area_m2": [1000.0],
            "footprint_area_m2": [250.0],
            "n_floors": [4],
            "height_m": [12.0],
            "U_wall_W_per_m2K": [0.5],
            "U_roof_W_per_m2K": [0.4],
            "SHGC": [0.45],
            "ACH": [0.6],
            "terminal_type": ["floor_heating"],
            "design_supply_return_C": ["45/35"],
            "tn_C": [20.0],
            "thermal_mass_kJ_per_m2K": [100.0],
            "internal_gains_W_per_m2": [3.5],
            "schedule_type": ["residential_24h"],
            "schedule_seed": [42],
            "existing_or_planned": ["existing"],
            "is_heated": [True],
            "zone_id": [0],
            "centroid_lon": [108.9],
            "centroid_lat": [34.2],
        }
    )
    buildings = load_buildings_from_gpkg("unused.gpkg", _read_layer=lambda path, layer: df)
    b = buildings[0]
    assert b.terminal_type == "floor_heating"
    assert b.design_supply_return_C == "45/35"
    assert b.tn_C == 20.0
    assert b.thermal_mass_kJ_per_m2K == 100.0
    assert b.internal_gains_W_per_m2 == 3.5
    assert b.schedule_type == "residential_24h"
    assert b.schedule_seed == 42
    assert b.existing_or_planned == "existing"
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_thermasim/test_composer_bridge.py::test_bridge_maps_thermal_columns -v`
Expected: FAIL（BuildingSpec 无字段或映射缺失）

- [ ] **Step 3: 实现映射**

`_COLUMN_MAP` 追加（`thermasim/data/composer_bridge.py:25-42`）：

```python
    # 2026-08-10 spec：逐栋热工/末端/时段/水力学
    "terminal_type": "terminal_type",
    "design_supply_return_C": "design_supply_return_C",
    "radiator_exp_b": "radiator_exp_b",
    "system_layout": "system_layout",
    "radiant_reduction": "radiant_reduction",
    "tn_C": "tn_C",
    "tn_range_C": "tn_range_C",
    "thermal_mass_kJ_per_m2K": "thermal_mass_kJ_per_m2K",
    "internal_gains_W_per_m2": "internal_gains_W_per_m2",
    "ventilation_ratio": "ventilation_ratio",
    "has_dhw": "has_dhw",
    "persons": "persons",
    "dhw_unit_L_per_person_day": "dhw_unit_L_per_person_day",
    "dhw_storage": "dhw_storage",
    "schedule_type": "schedule_type",
    "schedule_seed": "schedule_seed",
    "connection_type": "connection_type",
    "indoor_pressure_drop_kPa": "indoor_pressure_drop_kPa",
    "design_flow_t_per_h": "design_flow_t_per_h",
    "existing_or_planned": "existing_or_planned",
    "metering_and_thermostat": "metering_and_thermostat",
```

`_DEFAULTS` 追加（`thermasim/data/composer_bridge.py:45-59`，列缺失时兜底；注意与 BuildingSpec 默认值一致）：

```python
    "terminal_type": "radiator",
    "design_supply_return_C": "95/70",
    "radiator_exp_b": 0.3,
    "system_layout": "double_pipe",
    "radiant_reduction": 1.0,
    # 注意：tn_C 不得出现在 _DEFAULTS——None 语义（回退类型默认）。
    # 若写 "tn_C": 20.0，缺列时 industrial 会被硬塞 20.0 而非回退 16.0。
    "tn_range_C": 2.0,
    "ventilation_ratio": 0.0,
    "has_dhw": True,
    "dhw_storage": False,
    "schedule_type": "residential_24h",
    "connection_type": "direct",
    "indoor_pressure_drop_kPa": 15.0,
    "existing_or_planned": "existing",
    "metering_and_thermostat": False,
```

（`tn_C`/`thermal_mass_kJ_per_m2K`/`internal_gains_W_per_m2`/`persons`/`dhw_unit_L_per_person_day`/`schedule_seed`/`design_flow_t_per_h` 缺列时为 None——保持 BuildingSpec 的 None 语义，不填默认。注意 `_DEFAULTS` 循环 `kv.setdefault` 对 None 的处理：**数值字段保底段（第 107 行）只处理 floor_area/n_floors/height_m，不影响新字段**。）

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run pytest tests/test_thermasim/test_composer_bridge.py -v`
Expected: 全部 PASS

- [ ] **Step 5: 提交**

```bash
uv run ruff check thermasim/ && uv run mypy --strict thermasim/
git add thermasim/data/composer_bridge.py tests/test_thermasim/test_composer_bridge.py
git commit -m "feat(thermasim): composer_bridge 映射 21 项逐栋热工新列"
```

---

## Task 9: BuildingEnsemble — occupancy 时变内热 + DHW 小时负荷

**Files:**
- Modify: `thermasim/simulation/building_ensemble.py`（`__init__` + `step`）
- Modify: `thermasim/simulation/engine.py`（step() 调用点接线）
- Test: `tests/test_thermasim/test_building_ensemble.py`（扩展）

- [ ] **Step 1: 写失败测试（追加）**

```python
def test_step_occupancy_scales_internal_gains():
    """occupancy 数组缩放 Q_int：夜间低占用 → 室温下降。"""
    import numpy as np
    from contracts.sim_spec import BuildingSpec
    from thermasim.simulation.building_ensemble import BuildingEnsemble

    b = BuildingSpec(
        building_id="b1", floor_area_m2=1000.0, footprint_area_m2=250.0,
        height_m=12.0, internal_gains_W_per_m2=10.0,
        U_wall_W_per_m2K=0.5, U_roof_W_per_m2K=0.4, ACH=0.5,
    )
    ens = BuildingEnsemble([b])

    # 室外 0°C、无太阳、无供热（T_supply 与室温相等 → Q_supply≈0）
    high = ens.step(T_supply=20.0, T_amb=0.0, GHI=0.0, dt_h=0.5,
                    occupancy=np.array([1.0]))
    low = ens.step(T_supply=20.0, T_amb=0.0, GHI=0.0, dt_h=0.5,
                   occupancy=np.array([0.2]))
    # 低占用时室温下降更明显（Q_int 被缩放）
    assert low["T_indoor"][0] < high["T_indoor"][0]


def test_ensemble_precomputes_occupancy_arrays():
    """__init__ 依据 schedule_type+seed 预计算 occupancy 数组（winter/workday）。"""
    import numpy as np
    from contracts.sim_spec import BuildingSpec
    from thermasim.simulation.building_ensemble import BuildingEnsemble

    b1 = BuildingSpec(building_id="b1", floor_area_m2=1000.0,
                      footprint_area_m2=250.0, height_m=12.0,
                      schedule_type="office", schedule_seed=1)
    b2 = BuildingSpec(building_id="b2", floor_area_m2=1000.0,
                      footprint_area_m2=250.0, height_m=12.0,
                      schedule_type="residential_24h", schedule_seed=2)
    ens = BuildingEnsemble([b1, b2])
    occ = ens.occupancy_at(hour=10, season="winter", weekday=True)
    assert occ.shape == (2,)
    assert 0.0 <= occ[0] <= 1.0 and 0.0 <= occ[1] <= 1.0
    # 办公建筑 10 点占用率 > 住宅 10 点占用率
    assert occ[0] > occ[1]


def test_ensemble_dhw_hourly_load():
    """DHW 小时负荷 = Σ 0.001163·persons·unit·(tr−tl)/24 · 小时系数。"""
    import numpy as np
    import pytest
    from contracts.sim_spec import BuildingSpec
    from thermasim.simulation.building_ensemble import BuildingEnsemble

    b = BuildingSpec(building_id="b1", floor_area_m2=1000.0,
                     footprint_area_m2=250.0, height_m=12.0,
                     has_dhw=True, persons=30, dhw_unit_L_per_person_day=60.0,
                     schedule_type="residential_24h", schedule_seed=3)
    ens = BuildingEnsemble([b])
    hourly = ens.dhw_hourly_load_MW(weekday=True)
    daily_MWh = float(hourly.sum())  # 24h 和 = 日能量 [MW·h]
    # base_kW = 0.001163·persons·unit·(tr−tl)/24（平均小时 kW）；
    # Σfactor = 24（小时系数，mean≈1，Σ=24 语义）→ daily = base_kW×Σfactor/1e3
    expected_daily = 0.001163 * 30 * 60 * 55 / 1e3  # MW·h
    assert daily_MWh == pytest.approx(expected_daily, rel=0.05)
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/test_thermasim/test_building_ensemble.py -v`
Expected: FAIL（`BuildingEnsemble` 无 `occupancy_at`/`dhw_hourly_load_MW`，`step` 无 `occupancy` 参数）

- [ ] **Step 3: 实现 BuildingEnsemble 扩展**

`__init__` 尾部（`self._T_envelope = setpoints.copy()` 之后）追加：

```python
        # ---- 2026-08-10 spec：逐栋 schedule（occupancy/DHW 曲线重建）----
        self._schedule_types: list[str] = []
        self._schedule_seeds: list[int | None] = []
        self._dhw_base_kW: np.ndarray = np.zeros(self._n)
        for b in heated:
            self._schedule_types.append(b.schedule_type)
            self._schedule_seeds.append(b.schedule_seed)
            if b.has_dhw and b.persons and b.dhw_unit_L_per_person_day:
                # 日平均小时热负荷 [kW]（§6.1 式 6-5，T=24h，tr=60，tl=5）
                self._dhw_base_kW[self._schedule_types.index(b.schedule_type)] += (
                    0.001163 * b.persons * b.dhw_unit_L_per_person_day * 55.0 / 24.0
                )
```

新增公开方法：

```python
    def occupancy_at(self, hour: int, season: str, weekday: bool) -> np.ndarray:
        """逐栋 occupancy 乘数（确定性重建；无 seed → 类型级默认曲线）。"""
        from contracts.schedule import occupancy_curve

        out = np.empty(self._n)
        for i, (stype, seed) in enumerate(
            zip(self._schedule_types, self._schedule_seeds, strict=True)
        ):
            seed_i = int(seed) if seed is not None else 0
            out[i] = occupancy_curve(stype, season, weekday, seed_i)[hour % 24]
        return out

    def dhw_hourly_load_MW(self, weekday: bool) -> np.ndarray:
        """24h DHW 小时负荷 [MW]（逐栋 × 小时系数，聚合为数组求和）。"""
        from contracts.schedule import WEEKEND_FACTOR, dhw_hourly_factor

        hourly = np.zeros(24)
        for i, (stype, seed) in enumerate(
            zip(self._schedule_types, self._schedule_seeds, strict=True)
        ):
            if self._dhw_base_kW[i] <= 0.0:
                continue
            seed_i = int(seed) if seed is not None else 0
            # 周末缩放作用于日总量层（base）：weekend 时 base×WEEKEND_FACTOR；
            # 小时系数 Σ=24（mean≈1），不重复缩放
            factor = WEEKEND_FACTOR[stype] if not weekday else 1.0
            hourly += self._dhw_base_kW[i] * factor * dhw_hourly_factor(stype, seed_i)
        return hourly / 1e3  # kW → MW
```

注意：`_dhw_base_kW` 目前按 schedule_type 字符串查找索引有误（`self._schedule_types.index(...)` 取第一个匹配），**实现时改为按行号索引**：构建列表 `self._dhw_base_kW = [0.0] * self._n` 后 `for i, b in enumerate(heated): self._dhw_base_kW[i] = ...`（`__init__` 内 `heated` 与 `self._n` 对齐）。

`step()` 签名加 `occupancy: np.ndarray | None = None`，`Q_int` 用项改为：

```python
        Q_int_eff = (
            self._Q_int * occupancy
            if occupancy is not None
            else self._Q_int
        )
        rhs_indoor = (
            self._T_indoor
            + dt_s
            * (Q_int_eff + solar + Q_supply + g_inf * T_amb)
            / self._c_air
        )
```

（空集合分支在 `self._n == 0` 时提前 return，无需改。）

- [ ] **Step 4: engine.py 接线**

`grep -n "\.step(" thermasim/simulation/engine.py` 找到 BuildingEnsemble.step 调用点，传入 occupancy：

```python
        occ = ensemble.occupancy_at(hour=h, season=season, weekday=weekday)
        result = ensemble.step(T_supply=..., T_amb=..., GHI=..., dt_h=...,
                               occupancy=occ, commit=True)
```

`season` 由室外温度判定：`"winter" if T_amb < 10.0 else "summer"`；`weekday` 由仿真日历（若引擎无日历，第一版固定 `True`，注释说明）。DHW：`dhw_MW = ensemble.dhw_hourly_load_MW(weekday)` 在 zone 聚合处加入源侧需求（按仿真小时索引取 `dhw_MW[h % 24]`）。

- [ ] **Step 5: 运行测试确认通过**

Run: `uv run pytest tests/test_thermasim/ -v`
Expected: 新测试 PASS；既有 warm-up 测试无回归（`occupancy=None` 时行为不变；`test_engine_warmup.py` 若失败，检查是否为 occupancy 默认值导致——默认 `None` 不应改变行为）

- [ ] **Step 6: 提交**

```bash
uv run ruff check thermasim/ tests/test_thermasim/ && uv run mypy --strict thermasim/
git add thermasim/simulation/building_ensemble.py thermasim/simulation/engine.py \
       tests/test_thermasim/test_building_ensemble.py
git commit -m "feat(thermasim): occupancy 时变内热 + DHW 小时负荷（seed 重建，默认无扰动）"
```

---

## Task 10: forge 装配 + 前端类型同步

**Files:**
- Modify: `thermanexus/forge/scenario_builder.py`（building_stats 装配，找 meta.json 读取处）
- Modify: `frontend/types/scenario.ts`（BuildingStats）
- Modify: `frontend/types/city.ts:169-195`（BuildingProps 新字段）
- Modify: `frontend/components/city/*`（侧边栏详情卡片，最小）

- [ ] **Step 1: 写失败测试（forge）**

```python
# tests/forge/test_scenario_building_stats.py（新建，或并入既有 forge 测试）
"""forge 装配 meta building_stats → ScenarioModel（LP 不消费）。"""
import json

from contracts import ScenarioModel


def test_scenario_model_accepts_building_stats():
    scenario = ScenarioModel.model_validate(
        {
            "meta": {"id": "xian-001", "city": "西安", "version": "1.0"},
            "building_stats": {
                "design_heat_load_kW": {"zone_0": 18324.5},
                "dhw_avg_load_kW": {"zone_0": 320.5},
                "persons": {"zone_0": 15000.0},
                "heated_floor_area_m2": {"zone_0": 300000.0},
                "simultaneity_factor_kr": {"zone_0": 2.9},
            },
        }
    )
    assert scenario.building_stats is not None
    assert scenario.building_stats.design_heat_load_kW["zone_0"] == 18324.5
```

（若 ScenarioModel 的 `meta` 字段名不同，按 `contracts/scenario.py` 实际结构调整 fixture。）

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/forge/test_scenario_building_stats.py -v`
Expected: FAIL（ScenarioModel 无 building_stats 字段——Task 6 Step 6 已加则 PASS，此测试主要锁定装配）

- [ ] **Step 3: forge 装配**

`scenario_builder.py` 读 meta.json 处（`load_meta` 或等价函数）：把 `meta.get("building_stats")` 填入 ScenarioModel 的 `building_stats` 字段（存在才装配；LP 不消费，无公式改动）。

- [ ] **Step 4: 前端类型同步**

`frontend/types/scenario.ts` 追加：

```typescript
/** zone 级静态热指标（composer meta building_stats，优化层预备）。 */
export interface BuildingStats {
  design_heat_load_kW: Record<string, number>;
  dhw_avg_load_kW: Record<string, number>;
  persons: Record<string, number>;
  heated_floor_area_m2: Record<string, number>;
  simultaneity_factor_kr: Record<string, number>;
}
```

`frontend/types/city.ts` 的 BuildingProps 追加（可选字段，与 gpkg 列一致）：

```typescript
  terminal_type?: string;
  design_supply_return_C?: string;
  radiator_exp_b?: number;
  tn_C?: number;
  thermal_mass_kJ_per_m2K?: number;
  internal_gains_W_per_m2?: number;
  schedule_type?: string;
  existing_or_planned?: string;
```

- [ ] **Step 5: 侧边栏详情卡片（最小）**

在现有详情卡片组件（显示 era_idx/uWall 处）追加 3-4 行：末端类型、设计供回水温度、现状/规划。不新增着色维度（二期）。

- [ ] **Step 6: 验证**

Run: `cd frontend && npx tsc --noEmit`
Expected: 无错误

- [ ] **Step 7: 提交**

```bash
git add thermanexus/forge/scenario_builder.py tests/forge/ \
       frontend/types/scenario.ts frontend/types/city.ts frontend/components/city/
git commit -m "feat(forge+frontend): building_stats 装配（LP 预备）+ 前端类型/详情卡片"
```

---

## Task 11: 西安 --force 重 compose + 物理对标 + 性能

**Files:**
- Run: 数据重生成（不进 git，composed 目录已 gitignore）
- 产出: 对标结果记录（报告引用素材，可选落 `docs/`）

- [ ] **Step 1: 重 compose 西安**

Run: `uv run python -m composer compose 西安 --force --seed 42`
Expected: 成功；日志无 validation error；耗时记录（与历史 compose 对比，增量 ≤20% 预算）

- [ ] **Step 2: 数据抽查**

Run:
```bash
uv run python -c "
import geopandas as gpd
df = gpd.read_file('data/composed/city/西安/西安.gpkg', layer='buildings')
print('cols:', [c for c in ['terminal_type','design_supply_return_C','tn_C','thermal_mass_kJ_per_m2K','schedule_seed','existing_or_planned'] if c in df.columns])
print(df[['terminal_type','tn_C','schedule_type','existing_or_planned']].value_counts().head(10))
print('null seed:', df['schedule_seed'].isna().sum())
"
```
Expected: 新列存在、分布合理、seed 无空值

- [ ] **Step 3: 物理对标（附录 6-1 ±15%）**

Run:
```bash
uv run python -c "
import json, numpy as np
meta = json.load(open('data/composed/city/西安/西安_meta.json'))
stats = meta['building_stats']
floor = sum(stats['heated_floor_area_m2'].values())
load_kw = sum(stats['design_heat_load_kW'].values())
print(f'密度 {load_kw*1000/floor:.1f} W/m2, 总面积 {floor/1e6:.1f} 万m2')
"
```
Expected: 密度落在 30~67 W/m² 区间（居民主导城市）；若 zone 中商业/公共占比高则按分类型对照

- [ ] **Step 4: 回归全量**

Run: `uv run pytest -v --cov=thermanexus --cov-report=term-missing`（如耗时过长可仅跑 composer+thermasim+contracts）
Expected: 全绿

- [ ] **Step 5: 提交（若 docs 记录产出）**

```bash
git add docs/  # 仅当新增对标记录文档
git commit -m "docs: 西安重 compose 物理对标记录（负荷密度 vs 附录 6-1）"
```

---

## 自审记录（writing-plans 后检查）

**Spec 覆盖**：§3.1 Tier 1 全字段 → Task 3/4/5；§3.2 预留 → 注释（Task 2 字段注释 + spec 文档）；§4.1 gpkg 24+3 列 → Task 5；§4.2 npz 不动 → 无任务（扩展点已文档化）；§4.3 building_stats → Task 6；§4.4 contracts/schedule.py → Task 1；§5 扰动/守恒/确定性 → Task 1 测试 + Task 9；§6.1 thermasim → Task 8/9；§6.2 forge/scenario → Task 6 Step 6 + Task 10；§6.3 前端 → Task 10；§6.4 老城市 --force → Task 11；§7 测试策略 → 各 Task TDD + Task 11 对标；审阅修正（qf 分类型/building_type 修复列/质调节推导）→ Task 3/5/1。

**已知实现注意事项（写死进 Task）**：Task 4 的 `gains_base` 定义顺序、6a 列表长度恒为 total_n（逐行填充）、Task 9 的 `_dhw_base_kW` 按行号索引。**有意保留的宽松点**：Task 4 的 `system_layout`/`tn_range_C` 本期取常量（`"double_pipe"`/`2.0`）、Task 7 的 `validate` 签名按实际文件调整、Task 10 的 ScenarioModel fixture 按实际 meta 结构调整——实现时以源码为准，若与计划冲突按"保持既有契约"原则处理并在 commit message 注明。
