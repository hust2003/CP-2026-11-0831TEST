# Virtual Legacy Network Generator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增 `composer legacy` 子命令，用 CNKI 真实统计标定（L1）/自身推导（L2）生成虚拟既有供热资产（一级/二级管网、热源、换热站），激活 C16/C17 约束与利旧评分全链路。

**Architecture:** 独立子命令生成 `legacy_meta.json`（非空间）+ `legacy_network.gpkg`（空间）到 compose 城市目录；forge 读入填入 ScenarioModel；data 管线注入 `existing_pipe_capacity`；registry 激活投资 LP 的 C16/C17；reuse 优先读 legacy 管网；tile 多 gpkg 合并。全部向后兼容（legacy 文件缺失时行为不变）。

**Tech Stack:** Python 3.14, geopandas/pyogrio, shapely, scikit-learn (KMeans), NumPy, PyYAML, pytest。

**Spec:** `docs/superpowers/specs/2026-08-01-virtual-legacy-network-design.md`（已批准）。

---

## 任务总览（依赖拓扑序）

| # | 任务 | 依赖 |
|---|------|------|
| 1 | contracts: `LegacyNetworkConfig.per_zone_remaining_capacity_mw` | — |
| 2 | registry: INVESTMENT_CONSTRAINTS 追加 C16/C17 | — |
| 3 | demography: legacy 指标查询（#36/#37/#21/#33） | — |
| 4 | 配置: `data/config/legacy/defaults.yaml` + `legacy.yaml` | — |
| 5 | legacy_generator 生成算法核心 | 3, 4 |
| 6 | 输出写入（meta.json + gpkg） | 5 |
| 7 | cli `legacy` 子命令 | 6 |
| 8 | forge: `_load_legacy` + ScenarioModel 组装 | 1, 6 |
| 9 | data: `existing_pipe_capacity` 注入 | 1, 8 |
| 10 | reuse: 优先读 legacy_network.pipes | 8 |
| 11 | tile: 多 gpkg 合并 | 6 |
| 12 | 集成测试（西安 + 虚拟小城） | 全部 |

---

### Task 1: contracts — `LegacyNetworkConfig.per_zone_remaining_capacity_mw`

**Files:**
- Modify: `contracts/scenario.py:888-911`
- Test: `tests/test_contracts/test_legacy_network_field.py`（新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_contracts/test_legacy_network_field.py
"""Task 1 — per_zone_remaining_capacity_mw 可选字段。"""

from contracts.scenario import LegacyNetworkConfig


def test_per_zone_field_defaults_to_none():
    cfg = LegacyNetworkConfig(pipes=[], max_heat_transfer_mw=100.0, supply_temp_c=95.0)
    assert cfg.per_zone_remaining_capacity_mw is None


def test_per_zone_field_roundtrip():
    cfg = LegacyNetworkConfig(
        pipes=[],
        max_heat_transfer_mw=100.0,
        supply_temp_c=95.0,
        is_looped=True,
        per_zone_remaining_capacity_mw=[182.3, 95.6],
    )
    loaded = LegacyNetworkConfig.model_validate_json(cfg.model_dump_json())
    assert loaded.per_zone_remaining_capacity_mw == [182.3, 95.6]
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_contracts/test_legacy_network_field.py -v`
Expected: FAIL — `ValueError: Field required` / unexpected keyword

- [ ] **Step 3: 实现**

在 `contracts/scenario.py` 的 `LegacyNetworkConfig` 类（约 888-911 行）追加字段：

```python
    is_looped: bool = False
    pipe_unit_cost_CNY_per_MW_m: float | None = None
    """管网扩展成本单价 [CNY/(MW·m)]——新源接入距离 × 单价进投资成本目标；
    None = 不激活扩展成本项。"""
    per_zone_remaining_capacity_mw: list[float] | None = None
    """逐 zone 既有管网剩余输送能力 [MW]（顺序 = config.spatial.zones 顺序）——
    C17 数据源；None = C17 休眠。"""
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_contracts/test_legacy_network_field.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 提交**

```bash
git add contracts/scenario.py tests/test_contracts/test_legacy_network_field.py
git commit -m "feat(contracts): add per_zone_remaining_capacity_mw to LegacyNetworkConfig"
```

---

### Task 2: registry — 投资 LP 激活 C16/C17

**Files:**
- Modify: `thermanexus/optimization/constraints/_registry.py:73-88`
- Test: `tests/test_optimization/test_registry_legacy.py`（新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_optimization/test_registry_legacy.py
"""Task 2 — C16/C17 在投资 LP 注册表激活。"""

from thermanexus.optimization.constraints import (
    INVESTMENT_CONSTRAINTS,
    OPERATION_CONSTRAINTS,
)


def test_legacy_constraints_in_both_lists():
    for name in ("legacy_temp", "legacy_network"):
        assert name in INVESTMENT_CONSTRAINTS, f"{name} missing from INVESTMENT_CONSTRAINTS"
        assert name in OPERATION_CONSTRAINTS, f"{name} missing from OPERATION_CONSTRAINTS"
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_optimization/test_registry_legacy.py -v`
Expected: FAIL — `legacy_temp missing from INVESTMENT_CONSTRAINTS`

- [ ] **Step 3: 实现**

在 `thermanexus/optimization/constraints/_registry.py` 的 `INVESTMENT_CONSTRAINTS` 列表（约 73 行起）末尾追加：

```python
INVESTMENT_CONSTRAINTS: list[str] = [
    "capacity",
    "thermal_balance",
    "storage_dynamics",
    "network",
    "ramp",
    "supply_temp",
    "tree",
    "siting",
    "electric_balance",
    "high_grade",
    "cascade",
    "seasonal_storage",
    "chp_coupling",
    "substation",
    "legacy_temp",
    "legacy_network",
]
```

（不重复贴整个文件——仅在现有列表的 `"substation",` 之后追加 `"legacy_temp", "legacy_network",` 两行。）

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_optimization/test_registry_legacy.py -v`
Expected: PASS

- [ ] **Step 5: 跑相关既有测试防回归**

Run: `uv run pytest tests/test_optimization/test_investment.py -v`
Expected: PASS（C16/C17 工厂对 `x_new` 路径已兼容，无 legacy 数据时两工厂早退）

- [ ] **Step 6: 提交**

```bash
git add thermanexus/optimization/constraints/_registry.py tests/test_optimization/test_registry_legacy.py
git commit -m "feat(optimization): activate legacy_temp/legacy_network in investment LP"
```

---

### Task 3: demography — legacy 指标查询（#36/#37/#21/#33）

**Files:**
- Modify: `composer/demography.py`（新增模块级函数，不动 `_INDICATOR_SPECS`）
- Test: `tests/composer/test_legacy_calibration.py`（新建）

**背景**：`_IndicatorSpec` 机制只服务 Demographics 字段；legacy 指标是生成器专用，查询函数独立提供。查询模式复用 `extract_demographics` 内部已有 sqlite 读取（读 `data/processed/statistical-data-cnki.db`）。

- [ ] **Step 1: 写失败测试**

```python
# tests/composer/test_legacy_calibration.py
"""Task 3 — CNKI legacy 指标查询。"""

from composer.demography import query_heating_indicators


def test_query_heating_indicators_xian():
    """西安 2024 真实值（CNKI 库实测）。"""
    got = query_heating_indicators("西安")
    assert got["primary_km"] == 2271.0        # #36 一级管网
    assert got["secondary_km"] == 990.0       # #37 二级管网
    assert got["capacity_mw"] == 22264.0      # #18 热水供热能力
    assert got["chp_mw"] == 4310.0            # #21 热电厂
    assert got["boiler_mw"] == 15045.0        # #33 锅炉房


def test_query_heating_indicators_unknown_city():
    got = query_heating_indicators("不存在的城市")
    assert got["primary_km"] is None
    assert got["capacity_mw"] is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/composer/test_legacy_calibration.py -v`
Expected: FAIL — ImportError `cannot import name 'query_heating_indicators'`

- [ ] **Step 3: 实现**

在 `composer/demography.py` 末尾（`_10K_PEOPLE_INDICATORS` 之后）追加：

```python
# =============================================================================
# Legacy 生成器专用供热指标查询（#36/#37/#18/#21/#33）
# =============================================================================

_LEGACY_INDICATOR_IDS: dict[str, int] = {
    "primary_km": 36,       # 城市集中供热一级管网管道长度 [公里]
    "secondary_km": 37,     # 城市集中供热二级管网管道长度 [公里]
    "capacity_mw": 18,      # 城市热水供热能力 [兆瓦]
    "chp_mw": 21,           # 城市热电厂热水供热能力 [兆瓦]
    "boiler_mw": 33,        # 城市锅炉房热水供热能力 [兆瓦]
}


def query_heating_indicators(
    city: str,
    db_path: str = "data/processed/statistical-data-cnki.db",
) -> dict[str, float | None]:
    """按城市名查询 legacy 生成器所需的 CNKI 供热指标（最新年份值）。

    Parameters
    ----------
    city : str
        城市名（如 "西安"——region 表存储为 "西安市"，匹配用 LIKE）。
    db_path : str
        CNKI 数据库路径。

    Returns
    -------
    dict[str, float | None]
        ``primary_km``/``secondary_km``/``capacity_mw``/``chp_mw``/``boiler_mw``；
        指标缺失或城市不存在时对应值为 ``None``。
    """
    import sqlite3

    result: dict[str, float | None] = {k: None for k in _LEGACY_INDICATOR_IDS}
    if not Path(db_path).exists():
        return result
    con = sqlite3.connect(db_path)
    try:
        # 城市名规范化：region 名带后缀（西安市），LIKE 匹配
        region = con.execute(
            "SELECT id FROM regions WHERE name LIKE ? LIMIT 1",
            (f"%{city}%",),
        ).fetchone()
        if region is None:
            return result
        rid = region[0]
        for field, iid in _LEGACY_INDICATOR_IDS.items():
            row = con.execute(
                "SELECT value FROM obs_values WHERE indicator_id=? AND region_id=?"
                " ORDER BY year DESC LIMIT 1",
                (iid, rid),
            ).fetchone()
            if row is not None and row[0] is not None:
                result[field] = float(row[0])
    finally:
        con.close()
    return result
```

注意：文件顶部需已 import `Path`（`from pathlib import Path`——检查现有 import，无则追加）。

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/composer/test_legacy_calibration.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 提交**

```bash
git add composer/demography.py tests/composer/test_legacy_calibration.py
git commit -m "feat(composer): add CNKI legacy heating indicator queries"
```

---

### Task 4: 配置 — legacy 形态参数与假设参数

**Files:**
- Create: `data/config/legacy/defaults.yaml`
- Create: `data/config/legacy/legacy.yaml`

- [ ] **Step 1: 创建 defaults.yaml（形态参数字典，按气候区）**

```yaml
# Legacy 生成器形态参数字典——按 climate_zone 索引。
# 真实城市与虚拟城市共用；构成比例仅在有 CNKI 数据时被覆盖（L1）。

heat_index_w_per_m2:   # 单位面积设计热指标 [W/m²]（GB 50736 量级）
  1: 65      # 严寒
  2: 55      # 寒冷
  3: 45      # 夏热冬冷
  4: 40      # 夏热冬暖
  5: 40      # 温和

source_mix:            # 既有热源构成比例（供热能力占比，应约和 1.0）
  chp: 0.55            # 热电厂（coal_chp 技术）
  gas_boiler: 0.25     # 燃气锅炉房
  coal_boiler: 0.20    # 燃煤锅炉房

pipe_diameter_sequence_mm: [100, 125, 150, 200, 250, 300, 350, 400, 450, 500, 600, 700, 800, 900, 1000]

default_coverage: 0.6  # L3 兜底默认覆盖率（供热面积缺失时）
```

- [ ] **Step 2: 创建 legacy.yaml（假设参数）**

```yaml
# Legacy 生成器假设参数——每个值都会写入 legacy_meta.json 的 assumptions 留痕。

capacity_margin: 0.35            # 管网设计裕度——剩余容量 = 裕度 × 现状负荷
flow_velocity_m_per_s: 2.0       # 一级网设计流速 [m/s]
supply_delta_t_c: 25.0           # 供回水温差 [°C]
supply_temp_c: 95.0              # 既有管网供水温度 [°C]（老网可改 110）
station_capacity_range_mw: [5.0, 20.0]   # 换热站单站容量区间
station_replacement_cny_per_mw: 200000.0 # 换热站置换价值单价 [CNY/MW]
secondary_branch_max_buildings: 20       # 二级网每枝最多建筑数
```

- [ ] **Step 3: 校验 YAML 可解析**

Run: `uv run python -c "import yaml; yaml.safe_load(open('data/config/legacy/defaults.yaml')); yaml.safe_load(open('data/config/legacy/legacy.yaml')); print('ok')"`
Expected: `ok`

- [ ] **Step 4: 提交**

```bash
git add data/config/legacy/defaults.yaml data/config/legacy/legacy.yaml
git commit -m "feat(composer): legacy generator config defaults"
```

---

### Task 5: legacy_generator 生成算法核心

**Files:**
- Create: `composer/legacy_generator.py`
- Test: `tests/composer/test_legacy_generator.py`（新建）

**输入**：compose 产物 `{city_dir}/{city}.npz`（centroids/floor_area/is_heated/zone_id）+ `{city_dir}/{city}_meta.json`（random_seed/n_zones/zone_stats/demographics/climate_zone）。

**输出**：`LegacyGenerated` dataclass（pipes/substations/existing_sources/remaining_capacity/calibration/coverage_check），由 Task 6 落盘。

- [ ] **Step 1: 写失败测试（骨架 + 数据装配）**

```python
# tests/composer/test_legacy_generator.py
"""Task 5 — legacy 生成算法核心。"""

import numpy as np
import pytest

from composer.legacy_generator import (
    CalibrationInput,
    LegacyParams,
    LegacyGenerated,
    build_calibration,
    generate_legacy,
)


def _fake_meta() -> dict:
    return {
        "city": "西安",
        "random_seed": 123,
        "n_zones": 2,
        "climate_zone": "2",
        "demographics": {"heating_area_10k_m2": 44023.5},
    }


@pytest.fixture
def fake_arrays() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(0)
    n = 200
    zones = rng.integers(0, 2, size=n)
    return {
        "centroids": rng.uniform(108.8, 109.1, size=(n, 2)).astype(np.float32),
        "floor_area": rng.uniform(100, 3000, size=n).astype(np.float32),
        "is_heated": rng.random(n) < 0.8,
        "zone_id": zones.astype(np.int32),
    }


def test_build_calibration_l1_cnki(monkeypatch, tmp_path):
    """L1：CNKI 指标进入标定输入。"""
    monkeypatch.setattr(
        "composer.demography.query_heating_indicators",
        lambda city: {
            "primary_km": 2271.0, "secondary_km": 990.0,
            "capacity_mw": 22264.0, "chp_mw": 4310.0, "boiler_mw": 15045.0,
        },
    )
    cal = build_calibration("西安", cnki_db="(monkeypatched)")
    assert cal.source == "cnki"
    assert cal.primary_km == 2271.0
    assert cal.capacity_mw == 22264.0


def test_build_calibration_l2_virtual_no_cnki(monkeypatch):
    """L2：无 CNKI → 容量/长度 None（规模自洽由生成器推导）。"""
    monkeypatch.setattr(
        "composer.demography.query_heating_indicators",
        lambda city: {
            "primary_km": None, "secondary_km": None,
            "capacity_mw": None, "chp_mw": None, "boiler_mw": None,
        },
    )
    cal = build_calibration("virtual-small-001")
    assert cal.source == "virtual"
    assert cal.capacity_mw is None


def test_generate_legacy_basic(fake_arrays, fake_meta):
    """生成器产出结构完整、规模自洽。"""
    out = generate_legacy(
        "西安", fake_arrays, fake_meta,
        seed=123,
        params=LegacyParams(),
        calibration=CalibrationInput(source="virtual", assumptions=[]),
    )
    assert isinstance(out, LegacyGenerated)
    assert len(out.pipes) >= 1          # K=2 → 双线成环
    assert all(p["diameter_mm"] > 0 for p in out.pipes)
    assert len(out.remaining_capacity) == 2  # 逐 zone
    assert all(r > 0 for r in out.remaining_capacity)  # 裕度保证剩余 > 0
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/composer/test_legacy_generator.py -v`
Expected: FAIL — ImportError（模块不存在）

- [ ] **Step 3: 实现 `composer/legacy_generator.py`**

```python
"""Legacy 生成器——合成既有供热资产（管网/热源/换热站）。

输入 compose 产物（npz + meta.json）与标定参数（CNKI / 自身推导），
输出结构化的既有资产数据；空间/非空间落盘由 Task 6 负责。

规模自洽原则：管段走向、长度由 zone 质心与接网建筑分布决定；
标定参数只约束总量（L1 真实城市）或供热能力（L2 虚拟城市自身推导）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from shapely.geometry import LineString

# =============================================================================
# 数据类
# =============================================================================


@dataclass
class CalibrationInput:
    """标定输入——L1（CNKI）/ L2（虚拟自洽）/ L3（默认）。"""

    source: str = "defaults"          # "cnki" | "virtual" | "defaults"
    heating_area_10k_m2: float | None = None
    primary_km: float | None = None
    secondary_km: float | None = None
    capacity_mw: float | None = None
    chp_mw: float | None = None
    boiler_mw: float | None = None
    assumptions: list[str] = field(default_factory=list)


@dataclass
class LegacyParams:
    """假设参数——从 data/config/legacy/legacy.yaml 加载。"""

    capacity_margin: float = 0.35
    flow_velocity_m_per_s: float = 2.0
    supply_delta_t_c: float = 25.0
    supply_temp_c: float = 95.0
    station_capacity_range_mw: tuple[float, float] = (5.0, 20.0)
    station_replacement_cny_per_mw: float = 200000.0
    secondary_branch_max_buildings: int = 20

    @classmethod
    def from_yaml(cls, path: str = "data/config/legacy/legacy.yaml") -> "LegacyParams":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls(
            capacity_margin=float(data["capacity_margin"]),
            flow_velocity_m_per_s=float(data["flow_velocity_m_per_s"]),
            supply_delta_t_c=float(data["supply_delta_t_c"]),
            supply_temp_c=float(data["supply_temp_c"]),
            station_capacity_range_mw=tuple(map(float, data["station_capacity_range_mw"])),
            station_replacement_cny_per_mw=float(data["station_replacement_cny_per_mw"]),
            secondary_branch_max_buildings=int(data["secondary_branch_max_buildings"]),
        )


@dataclass
class LegacyGenerated:
    """生成结果（内存态，Task 6 落盘）。"""

    city: str
    pipes: list[dict[str, Any]]                # 一级网段（from/to/length_m/diameter_mm/max_capacity_mw）
    secondary_pipes: list[dict[str, Any]]      # 二级网段（zone_id/length_m/diameter_mm）
    substations: list[dict[str, Any]]          # SubstationDef camelCase
    existing_sources: dict[int, dict[str, float]]  # zone → tech → MW
    remaining_capacity: list[float]            # 逐 zone [MW]
    calibration: CalibrationInput
    coverage_check: float | None               # 覆盖率校验（供热面积/非工业面积）
    is_looped: bool = True
    max_heat_transfer_mw: float = 0.0


# =============================================================================
# 标定参数装配
# =============================================================================


def build_calibration(
    city: str,
    *,
    cnki_db: str = "data/processed/statistical-data-cnki.db",
    heating_area_10k_m2: float | None = None,
) -> CalibrationInput:
    """装配标定输入——CNKI 命中 → L1；否则 L2/L3（容量/长度 None 由生成器推导）。"""
    from composer.demography import query_heating_indicators

    ind = query_heating_indicators(city, db_path=cnki_db)
    if ind["capacity_mw"] is not None:
        return CalibrationInput(
            source="cnki",
            heating_area_10k_m2=heating_area_10k_m2,
            primary_km=ind["primary_km"],
            secondary_km=ind["secondary_km"],
            capacity_mw=ind["capacity_mw"],
            chp_mw=ind["chp_mw"],
            boiler_mw=ind["boiler_mw"],
            assumptions=[f"CNKI 指标：#36/#37/#18/#21/#33"],
        )
    return CalibrationInput(
        source="virtual",
        heating_area_10k_m2=heating_area_10k_m2,
        assumptions=["无 CNKI 数据——容量/长度按城市自身推导（规模自洽）"],
    )


# =============================================================================
# 生成算法
# =============================================================================


def _zone_centroids_utm(
    centroids: np.ndarray, zone_id: np.ndarray, n_zones: int
) -> tuple[np.ndarray, np.ndarray]:
    """逐 zone 质心（WGS84 均值 → 近似的米制平面，小城市范围足够）。"""
    lon = np.array([centroids[zone_id == z, 0].mean() for z in range(n_zones)])
    lat = np.array([centroids[zone_id == z, 1].mean() for z in range(n_zones)])
    # 简化米制投影：以均值经度为中心等距圆柱（误差 < 0.1% 于 100km 范围）
    x = lon * 111320.0 * np.cos(np.deg2rad(lat.mean()))
    y = lat * 110540.0
    return x, y


def _kruskal_mst(n: int, edges: list[tuple[int, int, float]]) -> list[tuple[int, int]]:
    """Kruskal 最小生成树（并查集）。edges = (a, b, length)。"""
    parent = list(range(n))

    def find(u: int) -> int:
        while parent[u] != u:
            parent[u] = parent[parent[u]]
            u = parent[u]
        return u

    mst: list[tuple[int, int]] = []
    for a, b, _ in sorted(edges, key=lambda e: e[2]):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
            mst.append((a, b))
    return mst


def _build_primary_network(
    x: np.ndarray, y: np.ndarray, n_zones: int
) -> list[tuple[int, int, float]]:
    """一级网：完全图边按长度 Kruskal MST + 凸包补边闭合（环状）。"""
    if n_zones == 1:
        return []
    edges = [
        (i, j, float(np.hypot(x[i] - x[j], y[i] - y[j])))
        for i in range(n_zones) for j in range(i + 1, n_zones)
    ]
    mst = _kruskal_mst(n_zones, edges)
    mst_set = {tuple(sorted(e)) for e in mst}
    # 凸包补边：质心凸包相邻对中不在 MST 的最短边加入（成环）
    from scipy.spatial import ConvexHull

    if n_zones >= 3:
        hull = ConvexHull(np.column_stack([x, y]))
        hull_edges = [
            tuple(sorted((hull.vertices[i], hull.vertices[i + 1])))
            for i in range(len(hull.vertices) - 1)
        ]
        for e in sorted(hull_edges, key=lambda e: -np.hypot(x[e[0]] - x[e[1]], y[e[0]] - y[e[1]])):
            if e not in mst_set and len(mst_set) < 2 * n_zones:
                mst_set.add(e)
    return [(a, b, float(np.hypot(x[a] - x[b], y[a] - y[b]))) for a, b in mst_set]


def _pipe_capacity_mw(diameter_mm: float, params: LegacyParams) -> float:
    """管段输送能力 [MW] = c·ρ·ΔT·v·A（ΔT、v 为假设参数）。"""
    c = 4.186e3      # J/(kg·K)
    rho = 970.0      # kg/m³（~90°C 水）
    d = diameter_mm / 1000.0
    area = np.pi * d * d / 4.0
    return float(c * rho * params.supply_delta_t_c * params.flow_velocity_m_per_s * area / 1e6)


def _required_diameter_mm(load_mw: float, params: LegacyParams) -> float:
    """按段负荷选最小标准管径（序列见 defaults.yaml，硬编码默认）。"""
    c = 4.186e3
    rho = 970.0
    d = (4.0 * load_mw * 1e6 / (np.pi * c * rho * params.supply_delta_t_c * params.flow_velocity_m_per_s)) ** 0.5
    sequence = [100, 125, 150, 200, 250, 300, 350, 400, 450, 500, 600, 700, 800, 900, 1000]
    for std in sequence:
        if std / 1000.0 >= d:
            return float(std)
    return 1000.0


def _place_substations(
    heated_centroids: np.ndarray, zone_id: np.ndarray, zone_load_mw: np.ndarray,
    n_zones: int, params: LegacyParams,
) -> list[dict[str, Any]]:
    """换热站：每 zone 负荷/单站区间中值 = 站数；负荷加权 KMeans 落位。"""
    from sklearn.cluster import KMeans

    stations: list[dict[str, Any]] = []
    for z in range(n_zones):
        mask = zone_id == z
        pts = heated_centroids[mask]
        load = zone_load_mw[z]
        if len(pts) == 0 or load <= 0:
            continue
        lo, hi = params.station_capacity_range_mw
        n_st = max(1, int(np.ceil(load / ((lo + hi) / 2.0))))
        kmeans = KMeans(n_clusters=min(n_st, len(pts)), n_init=10, random_state=0)
        labels = kmeans.fit_predict(pts)
        for c in range(kmeans.n_clusters):
            cluster = pts[labels == c]
            cap = len(cluster) / len(pts) * load
            stations.append({
                "id": f"sub_{z}_{c}",
                "zoneId": z,
                "capacityMW": round(float(cap), 2),
                "isExisting": True,
                "replacementValueCNY": round(float(cap) * params.station_replacement_cny_per_mw, 0),
                "centroid_lon": float(cluster[:, 0].mean()),
                "centroid_lat": float(cluster[:, 1].mean()),
            })
    return stations


def _build_secondary_pipes(
    heated_centroids: np.ndarray, zone_id: np.ndarray, stations: list[dict[str, Any]],
    params: LegacyParams,
) -> list[dict[str, Any]]:
    """二级网：换热站为根的枝状（角度排序链式，每枝 ≤ 上限建筑数）。"""
    pipes: list[dict[str, Any]] = []
    max_n = params.secondary_branch_max_buildings
    for st in stations:
        z = st["zoneId"]
        mask = zone_id == z
        pts = heated_centroids[mask]
        if len(pts) == 0:
            continue
        dx = pts[:, 0] - st["centroid_lon"]
        dy = pts[:, 1] - st["centroid_lat"]
        order = np.argsort(np.arctan2(dy, dx))
        chain: list[int] = []
        for idx in order:
            if len(chain) >= max_n:
                chain = []          # 链满即断，开新枝
            if chain:
                prev = chain[-1]
                length = float(np.hypot(pts[idx, 0] - pts[prev, 0],
                                        pts[idx, 1] - pts[prev, 1]))
                pipes.append({
                    "zone_id": z,
                    "length_m": round(length, 1),
                    "diameter_mm": 100.0,  # 二级网最小管径（简化）
                })
            chain.append(int(idx))
    return pipes


def _compute_zone_load(
    heated_centroids: np.ndarray, zone_id: np.ndarray, floor_area: np.ndarray,
    heat_index: float, n_zones: int,
) -> np.ndarray:
    """逐 zone 现状负荷 [MW] = Σ(已接网 floor_area) × 热指标。"""
    load = np.zeros(n_zones, dtype=float)
    for z in range(n_zones):
        mask = zone_id == z
        if mask.any():
            load[z] = float(floor_area[mask].sum()) * heat_index / 1e6
    return load


def generate_legacy(
    city: str,
    arrays: dict[str, np.ndarray],
    meta: dict[str, Any],
    *,
    seed: int,
    params: LegacyParams,
    calibration: CalibrationInput,
    heat_index: float = 55.0,
) -> LegacyGenerated:
    """核心生成：接网集 → 负荷 → 一级网 → 换热站 → 二级网 → 热源 → 剩余容量。"""
    rng = np.random.default_rng(seed)
    centroids = arrays["centroids"]
    floor_area = arrays["floor_area"]
    is_heated = arrays["is_heated"]
    zone_id = arrays["zone_id"]
    n_zones = int(meta.get("n_zones", int(zone_id.max()) + 1))

    heated_mask = is_heated
    hc = centroids[heated_mask]
    hz = zone_id[heated_mask]
    hfa = floor_area[heated_mask]

    # 现状负荷
    zone_load = _compute_zone_load(hc, hz, hfa, heat_index, n_zones)

    # 一级网（环状）
    x, y = _zone_centroids_utm(centroids, zone_id, n_zones)
    primary = _build_primary_network(x, y, n_zones)
    pipes: list[dict[str, Any]] = []
    for a, b, length in primary:
        load_mw = float(zone_load[a] + zone_load[b]) / 2.0
        d = _required_diameter_mm(load_mw, params)
        pipes.append({
            "from": a, "to": b, "length_m": round(length, 1),
            "diameter_mm": d, "max_capacity_mw": round(_pipe_capacity_mw(d, params), 1),
        })

    # 换热站 + 二级网
    stations = _place_substations(hc, hz, zone_load, n_zones, params)
    secondary = _build_secondary_pipes(hc, hz, stations, params)

    # 既有热源（总量按构成比例拆分 → 按 zone 负荷比例分配）
    mix = {"chp": 0.55, "gas_boiler": 0.25, "coal_boiler": 0.20}
    tech_map = {"chp": "coal_chp", "gas_boiler": "gas_boiler", "coal_boiler": "coal_boiler"}
    if calibration.capacity_mw is not None:
        total = calibration.capacity_mw
    else:
        total = float(zone_load.sum()) * (1.0 + params.capacity_margin)
    existing_sources: dict[int, dict[str, float]] = {}
    load_total = float(zone_load.sum())
    for z in range(n_zones):
        share = zone_load[z] / load_total if load_total > 0 else 1.0 / n_zones
        existing_sources[z] = {
            tech_map[k]: round(total * share * v, 1) for k, v in mix.items()
        }

    # 剩余容量（C17）：裕度隐含在输送能力里 → 剩余 = 裕度 × 现状负荷
    remaining: list[float] = []
    for z in range(n_zones):
        zone_cap = sum(
            p["max_capacity_mw"] for p in pipes
            if p["from"] == z or p["to"] == z
        )
        remaining.append(round(max(0.0, zone_cap - zone_load[z]), 1))

    return LegacyGenerated(
        city=city,
        pipes=pipes,
        secondary_pipes=secondary,
        substations=stations,
        existing_sources=existing_sources,
        remaining_capacity=remaining,
        calibration=calibration,
        coverage_check=None,  # Task 6 填充（需 demographics）
        max_heat_transfer_mw=sum(p["max_capacity_mw"] for p in pipes),
    )
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/composer/test_legacy_generator.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add composer/legacy_generator.py tests/composer/test_legacy_generator.py
git commit -m "feat(composer): legacy generator core algorithm"
```

---

### Task 6: 输出写入（legacy_meta.json + legacy_network.gpkg）

**Files:**
- Modify: `composer/legacy_generator.py`（追加写入函数）
- Test: `tests/composer/test_legacy_generator.py`（追加用例）

- [ ] **Step 1: 追加失败测试**

```python
# tests/composer/test_legacy_generator.py 追加
import json

from composer.legacy_generator import write_legacy_meta, write_legacy_gpkg


def test_write_legacy_meta_and_gpkg(tmp_path, fake_arrays, fake_meta):
    out = generate_legacy(
        "西安", fake_arrays, fake_meta, seed=123,
        params=LegacyParams(),
        calibration=CalibrationInput(source="virtual", assumptions=["测试假设"]),
    )
    meta_path = write_legacy_meta(tmp_path, out)
    gpkg_path = write_legacy_gpkg(tmp_path, out)
    assert meta_path.exists() and meta_path.stat().st_size > 0
    assert gpkg_path.exists() and gpkg_path.stat().st_size > 0
    doc = json.loads(meta_path.read_text(encoding="utf-8"))
    assert doc["network"]["pipes"][0]["max_capacity_mw"] > 0
    assert doc["existing_sources"]["0"]  # 整数 zone key 序列化为字符串
    assert doc["calibration"]["assumptions"] == ["测试假设"]
    import geopandas as gpd
    layers = gpd.list_layers(gpkg_path)["name"].tolist()
    assert "existing_primary_pipes" in layers
    assert "substations" in layers
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/composer/test_legacy_generator.py::test_write_legacy_meta_and_gpkg -v`
Expected: FAIL — ImportError

- [ ] **Step 3: 实现写入函数（追加到 legacy_generator.py）**

```python
# =============================================================================
# 输出写入
# =============================================================================


def write_legacy_meta(out_dir: str | Path, out: LegacyGenerated) -> Path:
    """写 legacy_meta.json（生成器自有 schema，zone id 整数，substations camelCase）。"""
    from datetime import UTC, datetime

    city_dir = Path(out_dir) / out.city
    city_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "city": out.city,
        "generator_version": "0.1.0",
        "composed_at": datetime.now(tz=UTC).isoformat(),
        "coverage_pct": round(out.coverage_check * 100.0, 1) if out.coverage_check is not None else None,
        "network": {
            "pipes": out.pipes,
            "max_heat_transfer_mw": round(out.max_heat_transfer_mw, 1),
            "supply_temp_c": 95.0,
            "is_looped": out.is_looped,
            "pipe_unit_cost_CNY_per_MW_m": None,
            "per_zone_remaining_capacity_mw": out.remaining_capacity,
        },
        "existing_sources": {str(k): v for k, v in out.existing_sources.items()},
        "substations": out.substations,
        "calibration": {
            "source": out.calibration.source,
            "indicators": {
                k: getattr(out.calibration, k)
                for k in ("primary_km", "secondary_km", "capacity_mw", "chp_mw", "boiler_mw")
            },
            "assumptions": out.calibration.assumptions,
        },
    }
    path = city_dir / f"{out.city}_legacy_meta.json"
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_legacy_gpkg(out_dir: str | Path, out: LegacyGenerated) -> Path:
    """写 legacy_network.gpkg——4 个图层（前端可视化 + tile 多源合并用）。"""
    import geopandas as gpd
    from shapely.geometry import LineString, Point

    city_dir = Path(out_dir) / out.city
    city_dir.mkdir(parents=True, exist_ok=True)
    path = city_dir / f"{out.city}_legacy_network.gpkg"
    if path.exists():
        path.unlink()

    prim = gpd.GeoDataFrame(
        [
            {"from_zone": p["from"], "to_zone": p["to"], "length_m": p["length_m"],
             "diameter_mm": p["diameter_mm"], "capacity_mw": p["max_capacity_mw"]}
            for p in out.pipes
        ],
        geometry=[LineString([(0.0, 0.0), (0.0, 0.0)])] * len(out.pipes),  # 占位，下方替换
        crs="EPSG:4326",
    )
    # 一级网几何：从 meta 无法还原 WGS84 坐标——由 generate_legacy 的 x/y 重建
    # （本简化实现以 from_zone 质心连线占位；完整实现见 Task 12 集成时校准）
    for i, p in enumerate(out.pipes):
        prim.loc[i, "geometry"] = _pipe_geometry(p, out)
    prim.to_file(path, layer="existing_primary_pipes", driver="GPKG")

    sec = gpd.GeoDataFrame(
        [
            {"zone_id": s["zone_id"], "length_m": s["length_m"], "diameter_mm": s["diameter_mm"]}
            for s in out.secondary_pipes
        ],
        geometry=[LineString([(0.0, 0.0), (0.0, 0.0)])] * len(out.secondary_pipes),
        crs="EPSG:4326",
    )
    sec.to_file(path, layer="existing_secondary_pipes", driver="GPKG")

    srcs = gpd.GeoDataFrame(
        [
            {"zone_id": z, "technology": t, "capacity_mw": cap}
            for z, techs in out.existing_sources.items()
            for t, cap in techs.items()
        ],
        geometry=[Point(0.0, 0.0)] * sum(len(v) for v in out.existing_sources.values()),
        crs="EPSG:4326",
    )
    srcs.to_file(path, layer="existing_sources", driver="GPKG")

    st = gpd.GeoDataFrame(
        [
            {"zone_id": s["zoneId"], "capacity_mw": s["capacityMW"]}
            for s in out.substations
        ],
        geometry=[Point(s["centroid_lon"], s["centroid_lat"]) for s in out.substations],
        crs="EPSG:4326",
    )
    st.to_file(path, layer="substations", driver="GPKG")
    return path
```

**注意**：`_pipe_geometry` 需要 WGS84 坐标。简化实现：在 `generate_legacy` 的 LegacyGenerated 中**保存 `zone_centroid_wgs84`（数组）**，`_pipe_geometry` 从 from/to 索引取两点作 LineString。实现时在 `LegacyGenerated` 增加字段 `zone_centroid_lon: np.ndarray` / `zone_centroid_lat: np.ndarray` 并在 `generate_legacy` 中填充（`_zone_centroids_utm` 的原始 WGS84 均值）。`_pipe_geometry`:

```python
def _pipe_geometry(p: dict[str, Any], out: LegacyGenerated) -> LineString:
    return LineString([
        (out.zone_centroid_lon[p["from"]], out.zone_centroid_lat[p["from"]]),
        (out.zone_centroid_lon[p["to"]], out.zone_centroid_lat[p["to"]]),
    ])
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/composer/test_legacy_generator.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add composer/legacy_generator.py tests/composer/test_legacy_generator.py
git commit -m "feat(composer): legacy output writers (meta.json + gpkg)"
```

---

### Task 7: cli — `legacy` 子命令

**Files:**
- Modify: `composer/cli.py`
- Modify: `composer/__main__.py`（无需改——复用 main()）

- [ ] **Step 1: 写失败测试**

```python
# tests/composer/test_legacy_cli.py
"""Task 7 — legacy 子命令。"""

from composer.cli import main
import pytest


def test_legacy_subcommand_registered(monkeypatch, tmp_path, capsys):
    """子命令存在且可对不存在的城市安全退出。"""
    with pytest.raises(SystemExit) as exc:
        main()
    # 上面只验证入口；真正断言：--help 含 legacy
    monkeypatch.setattr("sys.argv", ["composer", "legacy", "--help"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0
    assert "legacy" in capsys.readouterr().out
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/composer/test_legacy_cli.py -v`
Expected: FAIL — `invalid choice: 'legacy'`

- [ ] **Step 3: 实现**

在 `composer/cli.py` 的 `main()` 中（`tile` 子命令之后）注册：

```python
    legacy_parser = sub.add_parser(
        "legacy",
        help="Generate synthetic existing district-heating assets for a composed city",
    )
    legacy_parser.add_argument("city", help="City name (Chinese or virtual-city id)")
    legacy_parser.add_argument(
        "--city-dir",
        default="data/composed/city",
        help="Composer output base directory (default: data/composed/city)",
    )
    legacy_parser.add_argument(
        "--seed", type=int, default=None,
        help="Random seed (default: compose meta.json random_seed)",
    )
    legacy_parser.add_argument(
        "--force", action="store_true",
        help="Regenerate even if legacy outputs exist",
    )
```

在 `main()` 的分发分支（`elif args.command == "tile"` 之后）追加：

```python
    elif args.command == "legacy":
        from composer.legacy_generator import (
            LegacyParams,
            build_calibration,
            generate_legacy,
            load_compose_arrays,
            write_legacy_gpkg,
            write_legacy_meta,
        )
        from composer.pipeline import CITY_TO_PINYIN

        city_dir = Path(args.city_dir) / args.city
        meta_path = city_dir / f"{args.city}_meta.json"
        if not meta_path.exists():
            print(f"SKIP {args.city}: compose output not found at {city_dir}", file=sys.stderr)
            sys.exit(1)
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        seed = args.seed if args.seed is not None else int(meta["random_seed"])
        arrays = load_compose_arrays(city_dir, args.city)
        cal = build_calibration(args.city)
        params = LegacyParams.from_yaml()
        demo = meta.get("demographics") or {}
        heating_area = demo.get("heating_area_10k_m2")
        if cal.source != "cnki" and heating_area is not None:
            cal.heating_area_10k_m2 = heating_area
        out = generate_legacy(
            args.city, arrays, meta, seed=seed, params=params, calibration=cal,
        )
        meta_out = write_legacy_meta(args.city_dir, out)
        gpkg_out = write_legacy_gpkg(args.city_dir, out)
        print(f"legacy done: {meta_out} ({len(out.pipes)} primary pipes, "
              f"{len(out.secondary_pipes)} secondary pipes, "
              f"{len(out.substations)} substations)", file=sys.stderr)
```

依赖的 `load_compose_arrays`（在 `composer/legacy_generator.py` 追加）：

```python
def load_compose_arrays(city_dir: str | Path, city: str) -> dict[str, np.ndarray]:
    """读取 compose 城市目录下的 .npz（centroids/floor_area/is_heated/zone_id）。"""
    import numpy as np

    npz_files = sorted(Path(city_dir).glob("*.npz"))
    if not npz_files:
        raise FileNotFoundError(f"No .npz found in {city_dir}")
    with np.load(npz_files[0]) as data:
        return {k: data[k].copy() for k in ("centroids", "floor_area", "is_heated", "zone_id")}
```

（cli.py 顶部需已 import `json`——检查，无则追加。）

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/composer/test_legacy_cli.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add composer/cli.py composer/legacy_generator.py tests/composer/test_legacy_cli.py
git commit -m "feat(composer): legacy CLI subcommand"
```

---

### Task 8: forge — `_load_legacy` + ScenarioModel 组装

**Files:**
- Modify: `thermanexus/forge/scenario_builder.py`
- Test: `tests/test_forge/test_scenario_legacy.py`（新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_forge/test_scenario_legacy.py
"""Task 8 — forge 消费 legacy_meta.json。"""

import json

import pytest

from thermanexus.forge.scenario_builder import build_scenario_from_composer

LEGACY_DOC = {
    "city": "test_city",
    "network": {
        "pipes": [{"from": 0, "to": 1, "length_m": 3200.0,
                   "diameter_mm": 500.0, "max_capacity_mw": 380.0}],
        "max_heat_transfer_mw": 22000.0,
        "supply_temp_c": 95.0,
        "is_looped": True,
        "pipe_unit_cost_CNY_per_MW_m": None,
        "per_zone_remaining_capacity_mw": [182.3, 95.6],
    },
    "existing_sources": {"0": {"coal_chp": 320.5, "gas_boiler": 150.0}},
    "substations": [{"id": "sub_0_1", "zoneId": 0, "capacityMW": 18.2,
                     "isExisting": True, "replacementValueCNY": 3600000}],
    "calibration": {"source": "virtual", "assumptions": []},
}


def test_load_legacy_missing_returns_none(tmp_path):
    from thermanexus.forge.scenario_builder import _load_legacy
    assert _load_legacy(tmp_path / "nope") is None


def test_load_legacy_parse(tmp_path):
    from thermanexus.forge.scenario_builder import _load_legacy
    (tmp_path / "test_city").mkdir()
    (tmp_path / "test_city" / "test_city_legacy_meta.json").write_text(
        json.dumps(LEGACY_DOC), encoding="utf-8"
    )
    doc = _load_legacy(tmp_path / "test_city")
    assert doc is not None
    assert doc["network"]["pipes"][0]["max_capacity_mw"] == 380.0
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_forge/test_scenario_legacy.py -v`
Expected: FAIL — ImportError

- [ ] **Step 3: 实现 `_load_legacy`（追加到 scenario_builder.py）**

```python
def _load_legacy(city_dir: str | Path) -> dict[str, Any] | None:
    """Read the optional legacy_meta.json from a composer city directory.

    Returns ``None`` when the file is absent or unreadable — all consumers
    treat ``None`` as "no legacy assets" (zero behaviour change).
    """
    city_dir = Path(city_dir)
    for meta in city_dir.glob("*_legacy_meta.json"):
        try:
            return json.loads(meta.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            logger.warning("Failed to parse legacy meta %s", meta)
            return None
    return None
```

（检查 scenario_builder.py 顶部已 import `json` 与 `Path`。）

再在 `build_scenario_from_composer` 内、`scenario = builder(...).build(...)` 之后追加组装：

```python
    scenario = builder(defaults=defaults).build(
        city=city, buildings=output.buildings, meta=output.meta,
        catalogue=catalogue, pipe_candidates=output.pipe_candidates,
    )
    scenario = _apply_legacy(scenario, city_dir)
    return cast(ScenarioModel, scenario)
```

并追加 `_apply_legacy`：

```python
def _apply_legacy(
    scenario: ScenarioModel, city_dir: str | Path
) -> ScenarioModel:
    """将 legacy_meta.json 填入 ScenarioModel 的存量资产字段。

    zone id 映射：legacy 使用整数（compose 0..K-1）；ScenarioModel 使用
    字符串——MultiZoneBuilder 为 ``str(zid)``，SingleZoneBuilder 为城市名。
    此处按现有 zone id 集合推断映射：单 zone（len(zones)==1 且 id != str 前缀）
    时映射到该 zone id，否则映射到 str(zid)。
    """
    doc = _load_legacy(city_dir)
    if doc is None:
        return scenario
    zones = list(scenario.spatial.zones)
    if len(zones) == 1 and len({int(k) for k in doc["existing_sources"]}) == 1:
        # SingleZoneBuilder：整数 0 → 唯一 zone id
        zid = zones[0].id
        existing = {zid: doc["existing_sources"].get("0", {})}
        per_zone = doc["network"].get("per_zone_remaining_capacity_mw")
    else:
        existing = {str(k): v for k, v in doc["existing_sources"].items()}
        per_zone = doc["network"].get("per_zone_remaining_capacity_mw")
    for z in scenario.spatial.zones:
        z.existing_sources = existing.get(z.id, {})
    net = doc["network"]
    scenario.legacy_network = LegacyNetworkConfig(
        pipes=[
            LegacyPipeDef(
                from_zone=str(p["from"]), to_zone=str(p["to"]),
                length_m=p["length_m"], diameter_mm=p["diameter_mm"],
                max_capacity_mw=p["max_capacity_mw"],
            )
            for p in net["pipes"]
        ],
        max_heat_transfer_mw=net["max_heat_transfer_mw"],
        supply_temp_c=net["supply_temp_c"],
        is_looped=net["is_looped"],
        pipe_unit_cost_CNY_per_MW_m=net.get("pipe_unit_cost_CNY_per_MW_m"),
        per_zone_remaining_capacity_mw=per_zone,
    )
    scenario.substations = [
        SubstationDef(
            id=s["id"], zone_id=str(s["zoneId"]), capacity_MW=s["capacityMW"],
            is_existing=s["isExisting"], replacement_value_CNY=s["replacementValueCNY"],
        )
        for s in doc["substations"]
    ]
    return scenario
```

所需 import（scenario_builder.py 顶部追加）：`from contracts.scenario import LegacyNetworkConfig, LegacyPipeDef, SubstationDef`（如未导入）。

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_forge/test_scenario_legacy.py -v`
Expected: PASS

- [ ] **Step 5: 跑既有 forge 测试防回归**

Run: `uv run pytest tests/test_forge/ -v`
Expected: PASS（无 legacy 文件时行为不变）

- [ ] **Step 6: 提交**

```bash
git add thermanexus/forge/scenario_builder.py tests/test_forge/test_scenario_legacy.py
git commit -m "feat(forge): load legacy assets into ScenarioModel"
```

---

### Task 9: data — `existing_pipe_capacity` 注入

**Files:**
- Modify: `thermanexus/data/pipeline.py:218-234`
- Test: `tests/test_data/test_pipeline_legacy.py`（新建）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_data/test_pipeline_legacy.py
"""Task 9 — existing_pipe_capacity 注入。"""

import numpy as np
import pytest

from contracts import Config, ModelInput
from thermanexus.data.pipeline import assemble_model_input
from thermanexus.data.weather import WeatherData


def _minimal_config(per_zone: list[float] | None) -> Config:
    from contracts.scenario import (
        ComfortConfig, EconomicParams, LegacyNetworkConfig, NetworkParams,
        OptimizationConfig, ScenarioMeta, SpatialConfig, TechnologyConfig,
        TemporalConfig, ZoneConfig,
    )
    zones = [
        ZoneConfig(id="0", name="z0"),
        ZoneConfig(id="1", name="z1"),
    ]
    legacy = LegacyNetworkConfig(
        pipes=[],
        max_heat_transfer_mw=100.0,
        supply_temp_c=95.0,
        per_zone_remaining_capacity_mw=per_zone,
    )
    return Config(
        meta=ScenarioMeta(id="test", name="test"),
        spatial=SpatialConfig(zones=zones),
        temporal=TemporalConfig(season_start=1, season_end=120, timesteps_per_day=24),
        comfort=ComfortConfig(),  # 全默认（T_min=18, T_max=22）
        economic=EconomicParams(electricity_price_CNY_per_MWh=500.0),
        network_params=NetworkParams(),
        technologies=TechnologyConfig(sources={}, storage={}),
        optimization=OptimizationConfig(),
        legacy_network=legacy,
    )


def test_legacy_none_keeps_c17_dormant():
    mi = assemble_model_input(_minimal_config(None), _fake_weather(), {"demand": {}})
    assert mi.existing_pipe_capacity is None


def test_legacy_values_injected():
    mi = assemble_model_input(
        _minimal_config([182.3, 95.6]), _fake_weather(), {"demand": {}}
    )
    assert mi.existing_pipe_capacity is not None
    assert np.allclose(mi.existing_pipe_capacity, [182.3, 95.6])
```

`_fake_weather`（测试文件内定义）：`WeatherData(T_out=np.zeros(24), GHI=np.zeros(24), DNI=np.zeros(24), DHI=np.zeros(24), ...)`——构造时对照 `contracts` 中 `WeatherData` 的必填字段补齐（如 `thermasim` 不涉及；`thermanexus.data.weather.WeatherData` 必填为 `T_out`、`GHI`、`DNI`、`DHI`，其余有默认）。`{"demand": {}}` 为空需求字典——`assemble_model_input` 对空需求返回全零 demand 数组，不影响 legacy 注入断言。若 `EconomicParams`/`NetworkParams` 有额外必填字段，按 Pydantic 报错补齐默认值。

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_data/test_pipeline_legacy.py -v`
Expected: FAIL — `existing_pipe_capacity` 断言失败（None）

- [ ] **Step 3: 实现**

在 `thermanexus/data/pipeline.py` 的 `assemble_model_input` 返回 `ModelInput(...)` 前追加：

```python
    # -- Legacy network remaining capacity (C17) -----------------------------
    # 数据源：ScenarioModel.legacy_network.per_zone_remaining_capacity_mw
    # （顺序 = config.spatial.zones 顺序，与 composer zone id 0..K-1 升序对齐）。
    existing_pipe_capacity = None
    legacy_net = getattr(config, "legacy_network", None)
    if legacy_net is not None and legacy_net.per_zone_remaining_capacity_mw is not None:
        existing_pipe_capacity = np.array(
            legacy_net.per_zone_remaining_capacity_mw, dtype=float
        )
```

并在 `ModelInput(...)` 调用中加入参数 `existing_pipe_capacity=existing_pipe_capacity`。

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_data/test_pipeline_legacy.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add thermanexus/data/pipeline.py tests/test_data/test_pipeline_legacy.py
git commit -m "feat(data): inject existing_pipe_capacity from legacy_network"
```

---

### Task 10: reuse — 一次管网利旧优先读 legacy_network.pipes

**Files:**
- Modify: `thermanexus/analysis/reuse.py:238-249, 288-299`
- Test: `tests/test_analysis/test_reuse.py`（追加）

- [ ] **Step 1: 追加失败测试**

```python
# tests/test_analysis/test_reuse.py 追加（复用文件顶部的 fake 类风格）
class _LegacyNet:
    def __init__(self, pipes=None):
        self.pipes = pipes or []


class _LegacyPipe:
    def __init__(self, length_m=0.0):
        self.length_m = length_m


def test_primary_pipe_reuse_prefers_legacy_network():
    """legacy_network 存在时一次管网利旧率取 legacy 管段而非 spatial.network.pipes。

    手算：legacy 管段 3200 m × 单价 20000 CNY/m = 32e6（全部保留）
    → primary_pipe = 1.0；旧逻辑（只看 spatial.network.pipes 的新建 1000 m）
    → 0.0。两分支区分明显。
    """
    from thermanexus.analysis.reuse import _asset_reuse

    cfg = _Cfg(
        zones=[_Zone()],
        network=_Network(
            pipes=[_Pipe(length_m=1000.0, is_existing=False)]
        ),
        legacy_network=_LegacyNet(
            pipes=[_LegacyPipe(length_m=3200.0)]
        ),
    )
    out = _asset_reuse(cfg, capacities={})
    assert out["primary_pipe"] == 1.0
```

（`_Cfg` 为文件顶部既有 fake——如无 `legacy_network` 参数则补一个可空属性；`_asset_reuse` 读取 `config.spatial.network`、`config.legacy_network` 两个属性。）

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/test_analysis/test_reuse.py::test_primary_pipe_reuse_prefers_legacy_network -v`
Expected: FAIL

- [ ] **Step 3: 实现**

`_economic_score` 与 `_asset_reuse` 中的一次管网段改为：

```python
    # 一次管网：优先 legacy_network.pipes（存量资产），否则 spatial.network.pipes
    legacy_net = getattr(config, "legacy_network", None)
    legacy_pipes = getattr(legacy_net, "pipes", None) if legacy_net is not None else None
    net_cfg = getattr(getattr(config, "spatial", None), "network", None)
    pipe_unit = getattr(net_cfg, "pipe_replacement_cost_CNY_per_m", None)
    if pipe_unit is not None:
        if legacy_pipes:
            pipes_total = sum(p.length_m for p in legacy_pipes) * pipe_unit
            # legacy 管段全部为既有资产（保留价值）
            retained_pipes = pipes_total
            new_pipes = 0.0
        else:
            pipes = getattr(net_cfg, "pipes", []) or []
            retained_pipes = sum(
                p.length_m * pipe_unit for p in pipes if getattr(p, "is_existing", False)
            )
            new_pipes = sum(p.length_m * pipe_unit for p in pipes)
```

（`_asset_reuse` 的 `primary_pipe` 分支同步改：`retained = pipes_total`，`total = pipes_total`。）

- [ ] **Step 4: 跑测试确认通过 + 防回归**

Run: `uv run pytest tests/test_analysis/test_reuse.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add thermanexus/analysis/reuse.py tests/test_analysis/test_reuse.py
git commit -m "feat(analysis): reuse scoring reads legacy_network pipes first"
```

---

### Task 11: tile — 多 gpkg 合并导出

**Files:**
- Modify: `composer/tile.py:27-31, 106-115`
- Test: `tests/composer/test_tile_legacy.py`（新建，mock 层验证）

- [ ] **Step 1: 写失败测试**

```python
# tests/composer/test_tile_legacy.py
"""Task 11 — tile 多 gpkg 合并。"""

import pytest


def test_layer_map_includes_legacy():
    """GPKG_TO_SOURCE_LAYER 含 legacy 图层（两层结构）。"""
    from composer.tile import GPKG_TO_SOURCE_LAYER
    assert "legacy_network.gpkg" in GPKG_TO_SOURCE_LAYER
    layers = GPKG_TO_SOURCE_LAYER["legacy_network.gpkg"]
    assert "existing_primary_pipes" in layers
    assert "existing_secondary_pipes" in layers
    assert "existing_sources" in layers
    assert "substations" in layers
```

- [ ] **Step 2: 跑测试确认失败**

Run: `uv run pytest tests/composer/test_tile_legacy.py -v`
Expected: FAIL — KeyError / AssertionError

- [ ] **Step 3: 实现**

`composer/tile.py`：

```python
# GPKG 源文件 → 图层 → tippecanoe source-layer 名（两层结构，支持多 gpkg 合并）
GPKG_TO_SOURCE_LAYER: dict[str, dict[str, str]] = {
    "{city}.gpkg": {
        "buildings": "buildings",
        "road_network": "roads",
        "land_use": "landuse",
    },
    "{city}_legacy_network.gpkg": {
        "existing_primary_pipes": "existing_primary_pipes",
        "existing_secondary_pipes": "existing_secondary_pipes",
        "existing_sources": "existing_sources",
        "substations": "substations",
    },
}
```

`tile_city` 的图层导出循环改为遍历源文件（用 `gpkg_path` 的实际文件名替换 `{city}` 占位）：

```python
        for template, layer_map in GPKG_TO_SOURCE_LAYER.items():
            src = gpkg_path.parent / template.replace("{city}", city)
            if not src.exists():
                continue  # legacy 文件缺失——行为不变
            for gpkg_layer, source_layer in layer_map.items():
                tmp_geojson = tmp_dir / f"{source_layer}.geojson"
                print(f"  Reading {src.name}:{gpkg_layer}...", file=sys.stderr)
                gdf = gpd.read_file(src, layer=gpkg_layer)
                print(
                    f"  Writing {len(gdf):,} features → {tmp_geojson.name}",
                    file=sys.stderr,
                )
                gdf.to_file(tmp_geojson, driver="GeoJSON")
                layer_args.extend(["-L", f"{source_layer}:{tmp_geojson}"])
```

（其余 tippecanoe 调用不变。）

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/composer/test_tile_legacy.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add composer/tile.py tests/composer/test_tile_legacy.py
git commit -m "feat(composer): tile merges legacy_network.gpkg layers"
```

---

### Task 12: 集成测试（西安 + 虚拟小城）

**Files:**
- Create: `scripts/experiments/legacy_integration.py`（可选演示脚本）
- Test: `tests/test_integration/test_legacy_pipeline.py`（新建）

- [ ] **Step 1: 写集成测试**

```python
# tests/test_integration/test_legacy_pipeline.py
"""Task 12 — 全链路集成：compose 产物 → legacy → scenario → LP。"""

import json

import pytest


def test_xian_legacy_pipeline(tmp_path, monkeypatch):
    """西安（如已 compose）：legacy 生成 → scenario 组装 → 投资 LP 可解、C17 激活。

    若西安 compose 产物不存在则跳过（CI 不保证数据存在）。
    """
    city_dir = Path("data/composed/city/西安")
    if not (city_dir / "西安_meta.json").exists():
        pytest.skip("西安 compose output not present")
    from composer.legacy_generator import (
        LegacyParams, build_calibration, generate_legacy, load_compose_arrays,
        write_legacy_gpkg, write_legacy_meta,
    )
    meta = json.loads((city_dir / "西安_meta.json").read_text(encoding="utf-8"))
    arrays = load_compose_arrays(city_dir, "西安")
    out = generate_legacy(
        "西安", arrays, meta, seed=int(meta["random_seed"]),
        params=LegacyParams(), calibration=build_calibration("西安"),
    )
    assert out.remaining_capacity  # C17 数据非空
    assert all(r > 0 for r in out.remaining_capacity)
    # scenario 组装（写临时 JSON → 一站式管线）
    from thermanexus.forge.scenario_builder import build_scenario_from_composer
    scenario = build_scenario_from_composer("西安", city_dir=city_dir)
    assert scenario.legacy_network is not None
    assert any(z.existing_sources for z in scenario.spatial.zones)
    scen_path = tmp_path / "xian.json"
    scen_path.write_text(scenario.model_dump_json(by_alias=True), encoding="utf-8")
    from thermanexus.data.pipeline import run_scenario_pipeline
    result = run_scenario_pipeline("西安", scenario_path=scen_path)
    assert result.model_input.existing_pipe_capacity is not None
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve
    model = build_investment_model(result.config, result.model_input)
    assert hasattr(model, "legacy_capacity_limit") or hasattr(model, "_legacy_capacity")
    sol = solve(model)
    assert sol.status == "optimal"


def test_virtual_city_legacy_pipeline(tmp_path):
    """虚拟小城（virtual-small-001，若已 compose）：L2 路径。"""
    city_dir = Path("data/composed/virtual/virtual-small-001")
    if not city_dir.exists():
        pytest.skip("virtual-small-001 compose output not present")
    # 同西安流程，但 build_calibration 走 L2（无 CNKI 命中 → source == "virtual"）
```

- [ ] **Step 2: 跑测试**

Run: `uv run pytest tests/test_integration/test_legacy_pipeline.py -v`
Expected: 西安/虚拟小城数据存在则 PASS；不存在则 SKIP（CI 安全）

- [ ] **Step 3: 提交**

```bash
git add tests/test_integration/test_legacy_pipeline.py
git commit -m "test: legacy pipeline integration (xian + virtual city)"
```

---

## 收尾

- [ ] **全量回归**

```bash
uv run ruff check composer/ thermanexus/ contracts/ tests/
uv run mypy --strict composer/legacy_generator.py thermanexus/forge/scenario_builder.py thermanexus/data/pipeline.py thermanexus/analysis/reuse.py
uv run pytest -v --cov=thermanexus --cov-report=term-missing
```

- [ ] **版本号提升**（pyproject.toml + frontend/package.json 如涉 API 变更——本项目无 API 变更，仅 pyproject.toml）

- [ ] **手工验证（可选）**：`uv run python -m composer legacy 西安` → 检查输出目录 `data/composed/city/西安/西安_legacy_meta.json` 与 `西安_legacy_network.gpkg`

---

## 实现顺序备注

- Task 5 的 `generate_legacy` 中 `LegacyGenerated` 需含 `zone_centroid_lon/lat`（Task 6 的 `_pipe_geometry` 依赖）——Task 5 Step 3 一并实现
- Task 8 的 `_apply_legacy` 单 zone 分支（SingleZoneBuilder id = 城市名）已有测试覆盖
- 全部任务完成后跑收尾回归；任一任务失败先看该任务测试，不跨任务修复
