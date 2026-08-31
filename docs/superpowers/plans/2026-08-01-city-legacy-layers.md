# City 地图渲染 legacy 存量供热资产图层 — 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 前端 city 地图渲染 3 个 legacy 存量图层（一级管网/既有热源/换热站），composer 侧把 legacy 摘要物化进 `{city}_meta.json`。

**Architecture:** 数据侧——`composer legacy` 命令收尾时 `write_legacy_meta_summary()` 写 `legacy_network` 摘要进 meta.json，`compose_city` 重写 meta 后补回（防 `--force` 冲掉）。前端——`CityMeta.legacyNetwork` 驱动 ControlPanel「既有管网」总开关显隐；DeckGLMap 按 `hasLegacy` 构建 3 个 MVTLayer（复用现有 `makeVectorLayer` 模式）；hover/click 负载升级为判别联合 `CityHoverInfo`，BuildingTooltip 按 kind 渲染。

**Tech Stack:** Python (composer, pytest) · TypeScript strict + noUncheckedIndexedAccess (frontend, jest + ts-jest) · deck.gl MVTLayer + pmtiles。

**Spec:** `docs/superpowers/specs/2026-08-01-city-legacy-layers-design.md`（已批准并提交，`182027d`）

**已就绪数据（2026-08-01 实测，勿重复生成）：**
- `frontend/public/data/city/西安/西安_legacy_meta.json` + `西安_legacy_network.gpkg`
- `frontend/public/data/city/西安/西安.pmtiles`（已重建，含 existing_primary_pipes / existing_sources / substations 3 层；existing_secondary_pipes 被 tippecanoe 丢弃）

**目录约定（自审核实）：** cli 中 `city_dir = Path(args.city_dir) / city`（城市目录）传给 `legacy_outputs_exist`/`load_compose_arrays`；`write_legacy_meta`/`write_legacy_gpkg`/`write_legacy_meta_summary` 接收 **base 目录**（内部拼 `{base}/{city}/`）。两者一致，勿混用。

---

### Task 1: composer — write_legacy_meta_summary 函数

**Files:**
- Modify: `composer/legacy_generator.py`（新增函数，放在 `write_legacy_gpkg` 之后、`legacy_outputs_exist` 之前）
- Create: `tests/composer/test_legacy_meta_summary.py`

- [ ] **Step 1: 写失败测试**

（函数走 base 约定：文件在 `{base}/{city}/` 子目录下。）

```python
"""legacy_network 摘要写入 {city}_meta.json 的测试。"""

import json

from composer.legacy_generator import write_legacy_meta_summary


def _write_compose_meta(base, city="西安", **extra):
    city_dir = base / city
    city_dir.mkdir(parents=True, exist_ok=True)
    meta = {"city": city, "n_buildings": 5, "climate_zone": "2", **extra}
    p = city_dir / f"{city}_meta.json"
    p.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return p


def _write_legacy_meta(base, city="西安"):
    city_dir = base / city
    city_dir.mkdir(parents=True, exist_ok=True)
    doc = {
        "coverage_pct": 84.8,
        "network": {"pipes": [{"length_m": 1500.0}, {"length_m": 1400.0}]},
        "existing_sources": {
            "0": {"coal_chp": 1.0},
            "1": {"gas_boiler": 2.0, "coal_boiler": 3.0},
        },
        "substations": [{"id": "a"}, {"id": "b"}],
    }
    p = city_dir / f"{city}_legacy_meta.json"
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return p


def test_write_legacy_meta_summary_writes_summary(tmp_path):
    _write_compose_meta(tmp_path)
    _write_legacy_meta(tmp_path)

    out = write_legacy_meta_summary(tmp_path, "西安")

    assert out == tmp_path / "西安" / "西安_meta.json"
    meta = json.loads(out.read_text(encoding="utf-8"))
    assert meta["legacy_network"] == {
        "primary_pipes_km": 2.9,   # 2900 m / 1000
        "n_sources": 3,             # 1 + 2 条 zone×tech 记录
        "n_substations": 2,
        "coverage_pct": 84.8,
    }
    # 原字段保留，不破坏 compose 产物
    assert meta["n_buildings"] == 5


def test_write_legacy_meta_summary_missing_legacy_noop(tmp_path):
    """无 legacy 文件 → 返回 None，meta 不被创建/改动。"""
    _write_compose_meta(tmp_path)
    assert write_legacy_meta_summary(tmp_path, "西安") is None
    # meta 内容原样（无 legacy_network 键）
    meta = json.loads(
        (tmp_path / "西安" / "西安_meta.json").read_text(encoding="utf-8")
    )
    assert "legacy_network" not in meta


def test_write_legacy_meta_summary_missing_meta_noop(tmp_path):
    _write_legacy_meta(tmp_path)
    assert write_legacy_meta_summary(tmp_path, "西安") is None


def test_write_legacy_meta_summary_idempotent(tmp_path):
    _write_compose_meta(tmp_path)
    _write_legacy_meta(tmp_path)
    write_legacy_meta_summary(tmp_path, "西安")
    write_legacy_meta_summary(tmp_path, "西安")
    meta = json.loads(
        (tmp_path / "西安" / "西安_meta.json").read_text(encoding="utf-8")
    )
    assert meta["legacy_network"]["n_substations"] == 2  # 不累积
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/composer/test_legacy_meta_summary.py -q`
Expected: FAIL（ImportError: cannot import name 'write_legacy_meta_summary'）

- [ ] **Step 3: 实现**

在 `composer/legacy_generator.py` 的 `write_legacy_gpkg` 之后添加：

```python
def write_legacy_meta_summary(base_dir: str | Path, city: str) -> Path | None:
    """把 legacy 摘要写入 ``{base_dir}/{city}/{city}_meta.json`` 的 ``legacy_network`` 字段。

    摘要取 ``{city}_legacy_meta.json`` 顶层缩减视图——供前端判断 legacy
    资产存在性并驱动图层开关显隐（spec §3.1）。meta.json 或 legacy_meta.json
    缺失时返回 None（不动 meta）。

    Parameters
    ----------
    base_dir : str | Path
        Compose 输出 base 目录（含 ``{city}/`` 子目录——与 write_legacy_meta/
        write_legacy_gpkg 同约定）。
    city : str
        城市名。

    Returns
    -------
    Path | None
        更新后的 meta.json 路径；文件缺失时 None。
    """
    base = Path(base_dir)
    meta_path = base / city / f"{city}_meta.json"
    legacy_path = base / city / f"{city}_legacy_meta.json"
    if not (meta_path.exists() and legacy_path.exists()):
        return None
    with open(legacy_path, encoding="utf-8") as f:
        legacy = json.load(f)
    pipes = (legacy.get("network") or {}).get("pipes") or []
    sources = legacy.get("existing_sources") or {}
    summary = {
        "primary_pipes_km": round(
            sum(p.get("length_m", 0.0) for p in pipes) / 1000.0, 1
        ),
        "n_sources": sum(len(v) for v in sources.values()),
        "n_substations": len(legacy.get("substations") or []),
        "coverage_pct": legacy.get("coverage_pct"),
    }
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    meta["legacy_network"] = summary
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return meta_path
```

- [ ] **Step 4: 运行确认通过**

Run: `uv run pytest tests/composer/test_legacy_meta_summary.py -q`
Expected: PASS（4 passed）

- [ ] **Step 5: 提交**

```bash
git add composer/legacy_generator.py tests/composer/test_legacy_meta_summary.py
git commit -m "feat(composer): write legacy_network summary into city meta.json"
```

---

### Task 2: composer — cli 与 pipeline 接线（防 --force 冲掉字段）

**Files:**
- Modify: `composer/cli.py`（legacy 子命令收尾）
- Modify: `composer/pipeline.py`（compose_city 的 write_meta 调用之后）
- Modify: `tests/composer/test_legacy_cli.py`（追加）

- [ ] **Step 1: 写失败测试**

在 `tests/composer/test_legacy_cli.py` 追加（调用方式沿用现有 `monkeypatch.setattr("sys.argv", ...)` + `main()` 模式；不预写 legacy_meta——否则触发 skip 守卫）：

```python
def test_legacy_command_writes_meta_summary(monkeypatch, capsys, tmp_path):
    """legacy 命令收尾 → {city}_meta.json 写入 legacy_network 摘要。"""
    import json

    import numpy as np

    from composer.legacy_generator import CalibrationInput

    city_dir = tmp_path / "西安"
    city_dir.mkdir()
    (city_dir / "西安_meta.json").write_text(
        json.dumps({"city": "西安", "n_buildings": 3, "random_seed": 1}),
        encoding="utf-8",
    )
    np.savez(
        city_dir / "西安.npz",
        centroids=np.array([[1.0, 1.0], [2.0, 1.0]]),
        floor_area=np.array([500.0, 800.0]),
        is_heated=np.array([True, True]),
        zone_id=np.array([0, 1]),
    )

    # 避免查真实 CNKI 库；KMeans 与二级网几何单测已覆盖，此处替换
    monkeypatch.setattr(
        "composer.legacy_generator.build_calibration",
        lambda city: CalibrationInput(source="virtual", assumptions=[]),
    )
    monkeypatch.setattr(
        "composer.legacy_generator._place_substations",
        lambda *a, **k: [{"id": "s1", "zoneId": 0, "capacityMW": 5.0,
                          "isExisting": True, "replacementValueCNY": 1.0,
                          "centroid_lon": 1.0, "centroid_lat": 1.0}],
    )
    monkeypatch.setattr(
        "composer.legacy_generator._build_secondary_pipes", lambda *a, **k: []
    )
    monkeypatch.setattr(
        "sys.argv",
        ["composer", "legacy", "西安", "--city-dir", str(tmp_path)],
    )

    from composer.cli import main
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0

    meta = json.loads((city_dir / "西安_meta.json").read_text(encoding="utf-8"))
    assert meta["legacy_network"]["n_substations"] == 1
    # K=2 双线：2 边 × 1.0 km（质心水平相距 1.0）
    assert meta["legacy_network"]["primary_pipes_km"] == 2.0
```

（`pytest` 与 `json`/`numpy` import 若文件顶部已有则复用。）

- [ ] **Step 2: 运行确认失败**

Run: `uv run pytest tests/composer/test_legacy_cli.py -q`
Expected: 新测试 FAIL（meta 无 legacy_network 字段）

- [ ] **Step 3: 实现 cli 接线**

在 `composer/cli.py` legacy 分支中 `write_legacy_gpkg(args.city_dir, out)` 之后追加：

```python
        write_legacy_meta_summary(args.city_dir, city)
```

并在该分支的局部 import 块（`from composer.legacy_generator import (...)`）中加 `write_legacy_meta_summary`。

- [ ] **Step 4: pipeline 接线（compose 重跑保留字段）**

在 `composer/pipeline.py`：`meta_path = write_meta(...)` 调用结束之后、函数返回前追加：

```python
        # legacy 摘要保留：compose --force 重跑会重写 meta.json——若 legacy
        # 文件存在，把 legacy_network 字段补回（composer legacy 命令同样写入，
        # 幂等；无 legacy 文件时不动 meta）。
        from composer.legacy_generator import write_legacy_meta_summary

        write_legacy_meta_summary(out_dir, city)
```

（局部 import——保持 pipeline 顶层 import 面最小。**测试覆盖说明**：compose_city 无现成测试且 12 步无法轻量 mock，此接线由三处兜底——writer noop 测试（行为契约）、Task 2 cli 测试（同一函数全链路）、Task 8 真实数据验证。）

- [ ] **Step 5: 运行确认通过**

Run: `uv run pytest tests/composer/test_legacy_cli.py tests/composer/test_legacy_meta_summary.py tests/composer/test_legacy_generator.py -q`
Expected: 全部 PASS

- [ ] **Step 6: 提交**

```bash
git add composer/cli.py composer/pipeline.py tests/composer/test_legacy_cli.py
git commit -m "feat(composer): wire legacy summary into cli legacy + compose_city (preserve on --force)"
```

---

### Task 3: frontend — types/city.ts（类型契约）

**Files:**
- Modify: `frontend/types/city.ts`

- [ ] **Step 1: 添加类型（tsc 即测试；Task 3-7 之间允许中间态 tsc 失败，Task 7 收口）**

在 `frontend/types/city.ts` 的 CityMeta 定义之前添加：

```typescript
/** Legacy 存量供热资产摘要（composer legacy_network 字段的缩减视图）。
  存在即表示该城市有 legacy 资产——驱动「既有管网」图层开关显隐。 */
export interface LegacyNetworkSummary {
  /** 一级管网总长 (km)。 */
  primaryPipesKm: number;
  /** 既有热源 (zone×tech) 条目数。 */
  nSources: number;
  /** 换热站数量。 */
  nSubstations: number;
  /** 供热面积 / 总建筑面积（0–100，%。null = 无供热面积信息）。 */
  coveragePct: number | null;
}

/** Hover/click 负载——判别联合：建筑 / 既有热源 / 换热站。 */
export type CityHoverInfo =
  | { kind: "building"; props: BuildingProps }
  | { kind: "source"; zoneId: number; technology: string; capacityMw: number }
  | { kind: "substation"; zoneId: number; capacityMw: number };
```

`CityMeta` 增加字段（放在 `zonePartition` 之后）：

```typescript
  /** 存在且非 undefined 时该城市有 legacy 存量资产（composer legacy_network）。 */
  legacyNetwork?: LegacyNetworkSummary;
```

`FilterState` 增加（`showLandUse` 之后）：

```typescript
  /** Toggle the legacy existing-asset layers (primary pipes / sources / substations). */
  showLegacy: boolean;
```

- [ ] **Step 2: 提交**

```bash
git add frontend/types/city.ts
git commit -m "feat(frontend): CityHoverInfo union + LegacyNetworkSummary + showLegacy filter type"
```

---

### Task 4: frontend — city-data.ts 解析 legacy_network

**Files:**
- Modify: `frontend/lib/city-data.ts`
- Create: `frontend/lib/__tests__/city-data.test.ts`

- [ ] **Step 1: 写失败测试**

```typescript
import { fetchCityMeta } from "../city-data";

/** 最小 RawCityMeta——weather/energy_prices/demographics 用哑值。 */
function makeRawMeta(extra: Record<string, unknown> = {}) {
  return {
    city: "西安",
    composer_version: "0.1.4",
    composed_at: "2026-08-02",
    random_seed: 42,
    climate_zone: "2",
    station_id: 57048,
    n_buildings: 10,
    n_roads: 3,
    n_landuse: 2,
    weather: {
      station_name: "西安",
      distance_km: 1.0,
      climate_zone: "2",
      monthly_normals: {
        temperature_day_avg: Array(12).fill(10),
        temperature_day_max: Array(12).fill(15),
        temperature_day_min: Array(12).fill(5),
        humidity_avg: Array(12).fill(60),
        solar_daily_sum: Array(12).fill(3),
        wind_speed_avg: Array(12).fill(2),
      },
      typical_year_288h: { dry_bulb_temperature: [] },
    },
    energy_prices: {
      electricity_tou_8760h: null,
      electricity_flat: 600,
      electricity_tou_ratio: 1.0,
      gas_price_CNY_per_MWh: 3500,
      coal_price_CNY_per_MWh: 900,
      biomass_price_CNY_per_MWh: null,
    },
    demographics: {
      province: "陕西",
      population_total: 13000000,
      population_urban: 10000000,
      built_up_area_km2: 900,
      heating_area_10k_m2: 44023.5,
      heating_area_residential_10k_m2: 30000,
      heating_area_public_10k_m2: 14023.5,
      population_density_per_km2: 1000,
      heating_capacity_mw: 22264,
      year_of_data: 2024,
    },
    validation_warnings: [],
    ...extra,
  };
}

describe("fetchCityMeta legacy_network", () => {
  it("maps raw legacy_network to camelCase LegacyNetworkSummary", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => makeRawMeta({
        legacy_network: {
          primary_pipes_km: 290.3,
          n_sources: 39,
          n_substations: 1943,
          coverage_pct: 84.8,
        },
      }),
    } as Response);

    const meta = await fetchCityMeta("西安");
    expect(meta.legacyNetwork).toEqual({
      primaryPipesKm: 290.3,
      nSources: 39,
      nSubstations: 1943,
      coveragePct: 84.8,
    });
  });

  it("leaves legacyNetwork undefined when absent", async () => {
    global.fetch = jest.fn().mockResolvedValue({
      ok: true,
      json: async () => makeRawMeta(),
    } as Response);

    const meta = await fetchCityMeta("成都");
    expect(meta.legacyNetwork).toBeUndefined();
  });
});
```

- [ ] **Step 2: 运行确认失败**

Run: `cd frontend && npx jest lib/__tests__/city-data.test.ts`
Expected: FAIL（legacyNetwork undefined）

- [ ] **Step 3: 实现**

在 `frontend/lib/city-data.ts`：

```typescript
interface RawLegacyNetwork {
  primary_pipes_km: number;
  n_sources: number;
  n_substations: number;
  coverage_pct: number | null;
}
```

`RawCityMeta` 增加：`legacy_network?: RawLegacyNetwork;`

`transformCityMeta` 返回对象中（`zoneStats` 之后）增加：

```typescript
    legacyNetwork: raw.legacy_network
      ? {
          primaryPipesKm: raw.legacy_network.primary_pipes_km,
          nSources: raw.legacy_network.n_sources,
          nSubstations: raw.legacy_network.n_substations,
          coveragePct: raw.legacy_network.coverage_pct,
        }
      : undefined,
```

- [ ] **Step 4: 运行确认通过**

Run: `cd frontend && npx jest lib/__tests__/city-data.test.ts`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add frontend/lib/city-data.ts frontend/lib/__tests__/city-data.test.ts
git commit -m "feat(frontend): parse legacy_network summary in city-data transform"
```

---

### Task 5: frontend — ControlPanel 既有管网总开关

**Files:**
- Modify: `frontend/components/city/ControlPanel.tsx`
- Create: `frontend/components/city/__tests__/ControlPanel.test.tsx`

- [ ] **Step 1: 写失败测试**

```typescript
import { render, screen, fireEvent } from "@testing-library/react";
import ControlPanel from "../ControlPanel";
import type { FilterState } from "@/types/city";

const baseFilter: FilterState = {
  typeFilter: [],
  eraRange: [1960, 2025],
  colorBy: "buildingType",
  heatedOnly: false,
  showRoads: false,
  showLandUse: false,
  showLegacy: false,
};

describe("ControlPanel legacy toggle", () => {
  it("renders 既有管网 checkbox only when hasLegacy", () => {
    render(
      <ControlPanel filter={baseFilter} onChange={() => {}} viewMode="2d"
        onViewModeChange={() => {}} hasLegacy={false} />,
    );
    expect(screen.queryByText("既有管网")).toBeNull();
  });

  it("shows toggle and writes showLegacy on check", () => {
    const onChange = jest.fn();
    render(
      <ControlPanel filter={baseFilter} onChange={onChange} viewMode="2d"
        onViewModeChange={() => {}} hasLegacy />,
    );
    fireEvent.click(screen.getByText("既有管网"));
    expect(onChange).toHaveBeenCalledWith({ ...baseFilter, showLegacy: true });
  });
});
```

- [ ] **Step 2: 运行确认失败**

Run: `cd frontend && npx jest components/city/__tests__/ControlPanel.test.tsx`
Expected: FAIL（hasLegacy prop 不存在 / 开关缺失 / showLegacy 未写）

- [ ] **Step 3: 实现**

`ControlPanel.tsx`：

```typescript
interface ControlPanelProps {
  filter: FilterState;
  onChange: (f: FilterState) => void;
  viewMode: "2d" | "3d";
  onViewModeChange: (m: "2d" | "3d") => void;
  /** 城市有 legacy 存量资产时才显示「既有管网」开关。 */
  hasLegacy?: boolean;
}
```

函数签名解构增加 `hasLegacy = false`。图层区（土地利用 label 之后、Heated only 之前）添加：

```tsx
        {hasLegacy && (
          <label className="flex items-center gap-2 text-muted">
            <input
              type="checkbox"
              checked={filter.showLegacy}
              onChange={(e) =>
                onChange({ ...filter, showLegacy: e.target.checked })
              }
              className="accent-emerald-500"
            />
            既有管网
          </label>
        )}
```

- [ ] **Step 4: 运行确认通过**

Run: `cd frontend && npx jest components/city/__tests__/ControlPanel.test.tsx`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add frontend/components/city/ControlPanel.tsx frontend/components/city/__tests__/ControlPanel.test.tsx
git commit -m "feat(frontend): legacy network master toggle in ControlPanel"
```

---

### Task 6: frontend — BuildingTooltip 判别联合 + LegacyInfoCard

**Files:**
- Modify: `frontend/components/city/BuildingTooltip.tsx`
- Create: `frontend/components/city/LegacyInfoCard.tsx`
- Create: `frontend/components/city/__tests__/BuildingTooltip.test.tsx`
- Create: `frontend/components/city/__tests__/LegacyInfoCard.test.tsx`

- [ ] **Step 1: 写失败测试**

`frontend/components/city/__tests__/BuildingTooltip.test.tsx`：

```typescript
import { render, screen } from "@testing-library/react";
import BuildingTooltip from "../BuildingTooltip";
import type { CityHoverInfo } from "@/types/city";

const building: CityHoverInfo = {
  kind: "building",
  props: {
    buildingType: "residential", era: "2000", nFloors: 6,
    floorArea: 1200, uWall: 0.6, uRoof: 0.5, shgc: 0.3, ach: 0.5,
    isHeated: true, zoneId: 2,
  },
};
const source: CityHoverInfo = {
  kind: "source", zoneId: 0, technology: "coal_chp", capacityMw: 671.7,
};
const substation: CityHoverInfo = {
  kind: "substation", zoneId: 3, capacityMw: 9.97,
};

describe("BuildingTooltip kinds", () => {
  it("renders building type/floors/area", () => {
    render(<BuildingTooltip info={building} x={0} y={0} />);
    expect(screen.getByText("住宅")).toBeInTheDocument();
  });

  it("renders source technology + capacity MW", () => {
    render(<BuildingTooltip info={source} x={0} y={0} />);
    expect(screen.getByText(/coal_chp/)).toBeInTheDocument();
    expect(screen.getByText(/671\.7/)).toBeInTheDocument();
  });

  it("renders substation capacity MW", () => {
    render(<BuildingTooltip info={substation} x={0} y={0} />);
    expect(screen.getByText(/9\.97/)).toBeInTheDocument();
  });
});
```

`frontend/components/city/__tests__/LegacyInfoCard.test.tsx`：

```typescript
import { render, screen } from "@testing-library/react";
import LegacyInfoCard from "../LegacyInfoCard";
import type { CityHoverInfo } from "@/types/city";

describe("LegacyInfoCard", () => {
  it("renders source summary card", () => {
    render(
      <LegacyInfoCard
        info={{ kind: "source", zoneId: 1, technology: "gas_boiler", capacityMw: 305.3 }}
        onClose={() => {}}
      />,
    );
    expect(screen.getByText(/gas_boiler/)).toBeInTheDocument();
    expect(screen.getByText(/305\.3/)).toBeInTheDocument();
  });

  it("renders substation summary card", () => {
    render(
      <LegacyInfoCard
        info={{ kind: "substation", zoneId: 2, capacityMw: 18.2 }}
        onClose={() => {}}
      />,
    );
    expect(screen.getByText(/18\.2/)).toBeInTheDocument();
  });

  it("calls onClose on dismiss", () => {
    const onClose = jest.fn();
    render(
      <LegacyInfoCard
        info={{ kind: "source", zoneId: 0, technology: "coal_chp", capacityMw: 1 }}
        onClose={onClose}
      />,
    );
    fireEvent.click(screen.getByText("✕"));
    expect(onClose).toHaveBeenCalled();
  });
});
```

（`fireEvent` 需 import。）

- [ ] **Step 2: 运行确认失败**

Run: `cd frontend && npx jest components/city/__tests__/BuildingTooltip.test.tsx components/city/__tests__/LegacyInfoCard.test.tsx`
Expected: FAIL（BuildingTooltip prop 仍为 building / LegacyInfoCard 不存在）

- [ ] **Step 3: 实现 BuildingTooltip**

`BuildingTooltip.tsx` 整体替换（保持样式不变，prop 改为判别联合）：

```typescript
"use client";

import type { CityHoverInfo } from "@/types/city";

interface BuildingTooltipProps {
  info: CityHoverInfo;
  x: number;
  y: number;
}

const TYPE_LABELS: Record<string, string> = {
  residential: "住宅",
  commercial: "商业",
  industrial: "工业",
  public: "公共",
};

export default function BuildingTooltip({ info, x, y }: BuildingTooltipProps) {
  return (
    <div
      className="pointer-events-none absolute z-20 rounded-lg border border-border-strong
                 bg-surface/95 px-3 py-2 text-xs text-foreground shadow-lg"
      style={{ left: x + 12, top: y - 8 }}
    >
      {info.kind === "building" && (
        <>
          <p className="font-medium text-foreground">
            {TYPE_LABELS[info.props.buildingType] ?? info.props.buildingType}
          </p>
          <p>
            {info.props.nFloors}F · {info.props.floorArea}m² · U墙{info.props.uWall}
          </p>
          <p className="text-muted">Zone {info.props.zoneId}</p>
        </>
      )}
      {info.kind === "source" && (
        <>
          <p className="font-medium text-foreground">既有热源</p>
          <p>
            {info.technology} · {info.capacityMw} MW
          </p>
          <p className="text-muted">Zone {info.zoneId}</p>
        </>
      )}
      {info.kind === "substation" && (
        <>
          <p className="font-medium text-foreground">换热站</p>
          <p>{info.capacityMw} MW</p>
          <p className="text-muted">Zone {info.zoneId}</p>
        </>
      )}
    </div>
  );
}
```

- [ ] **Step 4: 实现 LegacyInfoCard**

`frontend/components/city/LegacyInfoCard.tsx`（侧边栏位置的紧凑信息卡——点击非建筑对象时显示）：

```typescript
"use client";

import type { CityHoverInfo } from "@/types/city";

interface LegacyInfoCardProps {
  info: Extract<CityHoverInfo, { kind: "source" | "substation" }>;
  onClose: () => void;
}

export default function LegacyInfoCard({ info, onClose }: LegacyInfoCardProps) {
  return (
    <div className="absolute right-0 top-0 z-10 m-3 w-64 rounded-lg border border-border-strong
                    bg-surface p-3 text-xs text-foreground shadow-lg">
      <div className="flex items-center justify-between">
        <p className="font-medium">
          {info.kind === "source" ? "既有热源" : "换热站"}
        </p>
        <button onClick={onClose} className="text-muted hover:text-foreground">
          ✕
        </button>
      </div>
      <p className="mt-2 text-muted">
        {info.kind === "source" && (
          <span>
            技术：{info.technology} · 容量：{info.capacityMw} MW
          </span>
        )}
        {info.kind === "substation" && (
          <span>容量：{info.capacityMw} MW</span>
        )}
      </p>
      <p className="text-muted">Zone {info.zoneId}</p>
    </div>
  );
}
```

- [ ] **Step 5: 运行确认通过**

Run: `cd frontend && npx jest components/city/__tests__/BuildingTooltip.test.tsx components/city/__tests__/LegacyInfoCard.test.tsx`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add frontend/components/city/BuildingTooltip.tsx frontend/components/city/LegacyInfoCard.tsx \
        frontend/components/city/__tests__/BuildingTooltip.test.tsx frontend/components/city/__tests__/LegacyInfoCard.test.tsx
git commit -m "feat(frontend): discriminated-union tooltip + legacy info card"
```

---

### Task 7: frontend — DeckGLMap 3 个 legacy 图层 + page 接线

**Files:**
- Modify: `frontend/components/city/DeckGLMap.tsx`
- Modify: `frontend/app/city/[city]/page.tsx`

- [ ] **Step 1: DeckGLMap 增加 hasLegacy + legacy 图层构建**

（此文件无 jest 测试——deck.gl WebGL 依赖，验证靠 tsc + Task 8 人工。若 `makeVectorLayer` 扩展与现有结构冲突，退路是 3 个独立 MVTLayer 直写——视觉与行为契约不变。）

`DeckGLMap.tsx`：

1. imports 增加：`import type { BuildingProps, ViewMode, FilterState, CityHoverInfo } from "@/types/city";`

2. 常量增加（模块级）：

```typescript
/** 既有热源技术分类色（MVT properties.technology → color）。 */
const SOURCE_COLORS: Record<string, RGB> = {
  coal_chp: [90, 90, 100],
  gas_boiler: [59, 140, 199],
  coal_boiler: [120, 110, 100],
};
const SUBSTATION_COLOR: RGB = [245, 166, 35];
const LEGACY_PIPE_COLOR: RGB = [40, 80, 160];
```

3. `DeckGLMapProps` 增加 `hasLegacy?: boolean`，解构默认 `hasLegacy = false`。

4. `makeVectorLayer` 扩展（render 返回增加 `radius?`、`lineColor?`、`lineWidth?` 已存在；pickable 参数化）：

```typescript
      const makeVectorLayer = (
        id: string,
        sourceLayer: string,
        pickable: boolean,
        render: (data: { properties: Record<string, unknown> }) => {
          fillColor: RGB;
          lineColor?: RGB;
          lineWidth?: number;
          elevation?: number;
          radius?: number;
        },
      ) => {
```

调用处更新（pickable 从 isBuildings 改为显式传参）：buildings `true`、roads/landuse `false`、legacy 点层 `true`、legacy 线层 `false`。GeoJsonLayer 内增补（放在 getFillColor 之后）：

```typescript
              getLineColor: (f: { properties: Record<string, unknown> }) =>
                render(f as never).lineColor ?? [50, 50, 50],
              getLineWidth: (f: { properties: Record<string, unknown> }) =>
                render(f as never).lineWidth ?? 1,
              pointRadiusUnits: "pixels",
              getRadius: (f: { properties: Record<string, unknown> }) =>
                render(f as never).radius ?? 3,
```

5. `buildLayers` 返回扩展为 `{ buildings; roads; landuse; legacyPrimary; legacySources; legacySubstations }`；landuse 之后追加（仅 hasLegacy 时构建，否则 null）：

```typescript
      // ---- Legacy existing-asset layers（西安等含存量资产的城市）-----
      // 数据由 tile 多 gpkg 合并进入 pmtiles；MVT 属性 snake_case：
      //   existing_primary_pipes: from_zone/to_zone/length_m/diameter_mm/capacity_mw
      //   existing_sources:      zone_id/technology/capacity_mw
      //   substations:           zone_id/capacity_mw
      const legacyPrimary = hasLegacy
        ? makeVectorLayer("existing_primary_pipes-mvt", "existing_primary_pipes", false, () => ({
            fillColor: TRANSPARENT,
            lineColor: LEGACY_PIPE_COLOR,
            lineWidth: 4,
          }))
        : null;
      const legacySources = hasLegacy
        ? makeVectorLayer("existing_sources-mvt", "existing_sources", true, (f) => ({
            fillColor: SOURCE_COLORS[f.properties.technology as string] ?? FALLBACK_COLOR,
            radius: 3 + 5 * Math.min(1, Number(f.properties.capacity_mw ?? 0) / 1000),
          }))
        : null;
      const legacySubstations = hasLegacy
        ? makeVectorLayer("substations-mvt", "substations", true, () => ({
            fillColor: SUBSTATION_COLOR,
            radius: 3,
          }))
        : null;
```

6. 图层 refs：增加 `legacyPrimaryLayerRef` / `legacySourcesLayerRef` / `legacySubstationsLayerRef`（`useRef<any>(null)`）。mount effect 中组装并过滤 null：

```typescript
      const { buildings, roads, landuse, legacyPrimary, legacySources, legacySubstations } = buildLayers();
      polygonLayerRef.current = buildings;
      roadsLayerRef.current = roads;
      landuseLayerRef.current = landuse;
      legacyPrimaryLayerRef.current = legacyPrimary;
      legacySourcesLayerRef.current = legacySources;
      legacySubstationsLayerRef.current = legacySubstations;
      const overlay = new MapboxOverlay({
        layers: [landuse, legacyPrimary, legacySources, legacySubstations, roads, buildings].filter(Boolean),
        interleaved: true,
      });
```

swap effect 同样处理（refs 赋值 + setProps 过滤 null）。cleanup effect 将 3 个新 ref 置 null。

7. visibility effect（与 roads/landuse 同模式）：

```typescript
  useEffect(() => {
    for (const ref of [legacyPrimaryLayerRef, legacySourcesLayerRef, legacySubstationsLayerRef]) {
      if (ref.current) ref.current.visible = filter.showLegacy;
    }
  }, [filter.showLegacy]);
```

8. hover/click 分发——新增映射函数 + 对 3 个 pickable 层（buildings、legacySources、legacySubstations）都接线（保留现有 polygonLayerRef 的接线方式）：

```typescript
  const toHoverInfo = (info: any): CityHoverInfo | null => {
    if (!info?.object?.properties) return null;
    const layerId: string = info.layer?.id ?? "";
    const p = info.object.properties;
    if (layerId === "existing_sources-mvt") {
      return {
        kind: "source",
        zoneId: Number(p.zone_id ?? 0),
        technology: String(p.technology ?? "unknown"),
        capacityMw: Number(p.capacity_mw ?? 0),
      };
    }
    if (layerId === "substations-mvt") {
      return {
        kind: "substation",
        zoneId: Number(p.zone_id ?? 0),
        capacityMw: Number(p.capacity_mw ?? 0),
      };
    }
    return { kind: "building", props: p as BuildingProps };
  };

  useEffect(() => {
    for (const ref of [polygonLayerRef, legacySourcesLayerRef, legacySubstationsLayerRef]) {
      if (!ref.current) continue;
      ref.current.onHover = (info: any) => {
        onHover?.(toHoverInfo(info), info.x, info.y);
        return true;
      };
      ref.current.onClick = (info: any) => {
        onClick?.(toHoverInfo(info));
        return true;
      };
    }
  }, [onHover, onClick]);
```

（替换原 polygonLayerRef 单独接线 effect。）

- [ ] **Step 2: page 接线（app/city/[city]/page.tsx）**

1. `DEFAULT_FILTER` 增加 `showLegacy: false`。
2. imports 增加 `LegacyInfoCard` 与 `CityHoverInfo` 类型。
3. `hovered`/`selected` state 类型改为 `CityHoverInfo | null`；`handleHover`/`handleClick` 签名改为 `(info: CityHoverInfo | null, x, y)` / `(info: CityHoverInfo | null)`。
4. `const hasLegacy = meta?.legacyNetwork !== undefined;` 传给 DeckGLMap 与 ControlPanel。
5. Tooltip：`{hovered && <BuildingTooltip info={hovered} x={hoverPos.x} y={hoverPos.y} />}`。
6. Sidebar 分派（TS 自动收窄，无需 cast）：

```tsx
        {selected?.kind === "building" && (
          <BuildingSidebar
            building={selected.props}
            city={decodedCity}
            onClose={() => setSelected(null)}
          />
        )}
        {selected && selected.kind !== "building" && (
          <LegacyInfoCard
            info={selected}
            onClose={() => setSelected(null)}
          />
        )}
```

- [ ] **Step 3: 类型检查**

Run: `cd frontend && npx tsc --noEmit`
Expected: PASS（0 errors——Task 3 中间态在此收口）

- [ ] **Step 4: 全前端测试**

Run: `cd frontend && npx jest components/city/__tests__ lib/__tests__/city-data.test.ts`
Expected: 全部 PASS

- [ ] **Step 5: 提交**

```bash
git add frontend/components/city/DeckGLMap.tsx "frontend/app/city/[city]/page.tsx"
git commit -m "feat(frontend): render legacy primary pipes/sources/substations layers"
```

---

### Task 8: 真实数据验证 + 版本 bump + 全量回归

**Files:**
- Modify: `pyproject.toml`（0.1.3 → 0.1.4）
- Modify: `frontend/package.json`（0.1.0 → 0.1.4——首次与 pyproject 对齐，注意 package.json 现为 0.1.0）
- Modify: `uv.lock`（uv lock 同步）
- 数据（不入库）：`frontend/public/data/city/西安/西安_meta.json` 补 legacy_network 摘要

- [ ] **Step 1: 给真实西安 meta 补摘要**

Run:
```bash
uv run python -c "from composer.legacy_generator import write_legacy_meta_summary; print(write_legacy_meta_summary('frontend/public/data/city', '西安'))"
python3 -c "import json; d=json.load(open('frontend/public/data/city/西安/西安_meta.json')); print(d['legacy_network'])"
```
Expected: `legacy_network` 含 primary_pipes_km≈290.3 / n_sources=39 / n_substations=1943 / coverage_pct=84.8

- [ ] **Step 2: 版本 bump**

`pyproject.toml` `version = "0.1.4"`；`frontend/package.json` `"version": "0.1.4"`；`uv lock`。

- [ ] **Step 3: 全量回归（Python）**

Run: `uv run pytest -q 2>&1 | tail -5`
Expected: 全绿（1413 passed 基线 + 新增）。**注意：legacy 文件已存在于共享 compose 目录——若 `test_peak_design_baseline` 失败，按 HANDOFF 第 2 节第 3 条处理（tmp 隔离或与用户确认口径），不得删 legacy 产物（答辩叙事依赖）。**

Run: `uv run ruff check thermanexus/ thermasim/ contracts/ composer/ && uv run mypy --strict thermanexus/ thermasim/ contracts/ composer/`
Expected: 全绿

- [ ] **Step 4: 全量前端**

Run: `cd frontend && npx tsc --noEmit && npx jest 2>&1 | tail -5`
Expected: 全绿

- [ ] **Step 5: 浏览器人工验收（西安 + 成都）**

- 打开 `http://localhost:3000/city/西安`（前端 dev server 需在跑）：出现「既有管网」开关 → 勾选 → 17 条一级管（深蓝）、39 热源点（分类色）、换热站（琥珀点）；hover 热源/换热站出 tooltip；点击出 LegacyInfoCard
- 打开 `http://localhost:3000/city/成都`：无「既有管网」开关
- 若 dev server 未在跑：`cd frontend && npm run dev`（后台）

- [ ] **Step 6: 提交**

```bash
git add pyproject.toml uv.lock frontend/package.json
git commit -m "chore: bump version to 0.1.4 (city legacy layer rendering)"
```

---

## 自审记录（self-review，2026-08-02）

**Spec 覆盖**：3.1（Task 1/2）✓ 3.2（Task 3/4）✓ 3.3 ControlPanel（Task 5）✓ DeckGLMap 3 层 + hover 联合（Task 6/7）✓ 3.4 边界（hasLegacy=false 不构建、空图层静默——Task 7）✓ 3.5 测试矩阵逐行对位（DeckGLMap 无单测——spec 明示 mock 难度，tsc + 人工兜底）✓ 3.6 验收（Task 8）✓

**首轮自审已修正（2026-08-01）**：
1. Task 1 测试目录约定 → base/{city}/ 布局（与 writer 函数一致）
2. Task 2 cli 测试：sys.argv 调用模式、删 legacy_meta 预写（防 skip 守卫）、补 random_seed、monkeypatch build_calibration、primary_pipes_km==2.0（双线 2 边）
3. Task 7 page 分派条件简化（TS 自动收窄，无 cast）
4. 版本 bump：package.json 0.1.0 → 0.1.4（首次对齐）
5. pipeline 接线测试标注兜底（不假装有测试）

**占位符扫描**：无 TBD/TODO；全部测试与实现代码给出。

**类型一致性**：`CityHoverInfo`（Task 3 定义，6/7 消费）；`LegacyNetworkSummary`（3/4/5/7 消费）；`showLegacy`（3/5/7 消费）；`hasLegacy` prop（5/7 消费，page 传入）；`write_legacy_meta_summary(base_dir, city)`（Task 1 定义，Task 2 两处调用：cli `(args.city_dir, city)`、pipeline `(out_dir, city)`）——跨任务签名一致。

**已知风险**：Task 7 Step 1 makeVectorLayer 扩展密集（render 闭包签名 + GeoJsonLayer 属性 + pickable 参数化）——退路为 3 个独立 MVTLayer 直写；Task 8 Step 3 peak_design_baseline 可能受共享目录 legacy 文件影响（HANDOFF 已知）。
