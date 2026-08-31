# Sprint 3 Gap Closure — 设计规格

> 版本 1.0 · 2026-06-20 · 32 项审查缺口清零 + 端到端管线跑通 + 前端可演示
> 基于 2026-06-20 全部 7 个包的实现审查结果

## 1. 目标与边界

**Sprint 3 退出标准**：
1. 全部 32 项审查缺口清零（PLANNED.md §6.4.1–§6.4e）
2. 端到端管线可运行：`scripts/run_all.py` 从气象数据→需求→优化→结果输出零错误
3. 前端 Dashboard 渲染不崩溃
4. 全部 7 个包覆盖率达标：data ≥85%, optimization ≥85%, forge ≥85%, physics ≥90%, analysis ≥90%, control ≥80%, api ≥60%

**明确排除**：
- LLM 协驾（Sprint 4–5）
- GISMapView.tsx（Sprint 4）
- 真实 PyTorch TFT/ResMLP 训练（Sprint 4）
- `solve_with_hydraulic_feedback()`（Sprint 4，依赖水力校核管线）
- C8 `_tree.py` 填充（Sprint 4，依赖 physics/distribution.py）
- C9 `_capture.py` 填充（Sprint 5）
- `_carbon_capture.py` 填充（Sprint 5）
- `cop_comparison.py`、`empirical_gap.py`、`admm_self_check.py`（Sprint 5）
- `suggest_substation_location()` MST（Sprint 4）
- `warmstart.py`、`hypergraph.py`、`coupling.py` 等（Sprint 5–6）

## 2. 执行策略

Gap-first，按依赖分层推进，每层内部可并行。

```
Layer 0: 单行修复（8 项，无依赖）         →  <1h
Layer 1: 签名/类型修正（4 项）             →  <1h
Layer 2: 测试补齐 + lint（3 项）           →  <2h
Layer 3: forge/ 功能补齐（OSM 道路）       →  ~3h
Layer 4: 气象数据 + 需求管线跑通           →  ~2h
Layer 5: PLANNED 原有 Sprint 3 新功能      →  ~5h
Layer 6: control/ ONNX 合成 + projection   →  ~2h
Layer 7: 端到端集成验证 + 前端             →  ~2h
```

总估算：约 18 小时。

关键依赖链：
- `load_weather()` → data pipeline → `/optimize` 真实数据求解
- `train_tft/ResMLP` stub → ONNX 合成 → control/ inference 测试激活
- `dispatch_variation_penalty` + 热源启停约束 → objectives.py + constraints/

## 3. 各层详细设计

### 3.1 Layer 0 — 单行修复（8 项并行）

| # | Gap | 文件 | 变更 |
|---|-----|------|------|
| L0-1 | D4 `type: ignore` | `thermanexus/data/calibration.py:21` | 删除 `# type: ignore[import-untyped]` |
| L0-2 | O5 pareto union | `thermanexus/optimization/pareto.py:41-49` | `filter_pareto_set()` 加 `if r.objective is None: continue` guard |
| L0-3 | O6 emission gap | `thermanexus/optimization/benchmarks.py:95` | 从 `lp_result` 提取真实排放值替换 0.0 硬编码 |
| L0-4 | F5 frontend tsconfig | `frontend/tsconfig.json` | 追加 `"noUncheckedIndexedAccess": true` |
| L0-5 | C6 1R1C 复用 | `thermanexus/control/mpc.py:_update_building_state()` | 改为 `from thermanexus.physics.building import Building1R1C; Building1R1C(params).demand_profile(...)` |
| L0-6 | F5 mypy 冗余 or | `thermanexus/forge/topology_candidate.py:168` | 修正 `or` 条件逻辑 |
| L0-7 | F5 osmnx 导入 | `thermanexus/forge/topology_candidate.py:80` | 修复条件导入使 mypy 可见 |
| L0-8 | F5 mypy 其他 | `thermanexus/forge/siting_substation.py:123,129` + `__init__.py:28` | dijkstra 类型修复 + `select_typical_days` 入 `__all__` |

### 3.2 Layer 1 — 签名/类型修正（4 项并行）

| # | Gap | 文件 | 变更 |
|---|-----|------|------|
| L1-1 | D2 HybridDemandSource | `thermanexus/data/demand_source.py` | 保持 `prior_type: str` 设计——回写规格文档。不修改代码 |
| L1-2 | F1 pipe_sizing 签名 | `thermanexus/forge/pipe_sizing.py` | `enumerate_pipe_diameters()` 补 `config: Config, model_input: ModelInput` 参数。从 `model_input.demand` 提取流量估算 |
| L1-3 | F3 diagnostics 签名 | `thermanexus/forge/diagnostics.py` | `audit_aggregation_error()` 补 `config: Config` 参数。`solve_fn` 改为必选（移除 fallback `_heuristic_cost()`），`n_typical_days_list` 默认值 `[6,12,18,24]` |
| L1-4 | F4 BuildingCluster | `thermanexus/forge/siting_substation.py` | 定义 `BuildingCluster` TypedDict（`id: str, x: float, y: float`），`candidates` 改为必选 `list[str]` |

### 3.3 Layer 2 — 测试补齐 + lint（3 项并行）

| # | Gap | 文件 | 变更 |
|---|-----|------|------|
| L2-1 | D3 demand_source 测试 | `tests/test_demand_source.py` | 新增 `TestHistoricalDemandSource`（2 tests: get_demand 返回 dict, 值非负）+ `TestHybridDemandSource`（3 tests: get_demand 返回 dict, 标定后值合理, 无 SCADA 数据时 ValueError） |
| L2-2 | A1 API 集成测试 | `tests/test_api_optimize.py` + `tests/test_api_pareto.py` | httpx 测试：`/health` 200, CRUD 往返, `/optimize` 求解 + schema 校验, `/pareto` 前沿 + schema 校验, YAML 往返 |
| L2-3 | A4 ruff 修复 | `thermanexus/api/routes/optimize.py` | N806 snake_case 变量（T_mean→t_mean 等 10 个）、B905 zip strict 4 个、F841 删未使用 T_len |

### 3.4 Layer 3 — forge/ 功能补齐

**L3-1 F2 OSM 道路最短路径**（~50 行）：

`thermanexus/forge/topology_candidate.py` `generate_candidate_pipes()`：若 `road_graph is not None` → 调 `osmnx.routing.shortest_path()` 算 OSM 道路距离。若 `road_graph is None` → 保持当前欧氏 ×1.3 fallback。

`_gis_filter_water()` → 从 shapely 空间查询替换当前 `return True` stub。无 GIS 图层数据时跳过过滤（非错误）。

### 3.5 Layer 4 — 气象 + 需求管线

**L4-1 D1 `load_weather()` 实现**（~40 行）：

```python
# thermanexus/data/weather.py

@lru_cache(maxsize=8)
def load_weather(
    lat: float, lon: float, year: int,
    season_start: str = "10-15", season_end: str = "04-15",
) -> WeatherData:
    """文件缓存 data/cache/{lat}_{lon}_{year}.parquet + LRU 内存加速。

    双路径：尝试 Open-Meteo API → 不可用时 fallback 合成气象。
    """
    start, end = _season_date_range(year, season_start, season_end)
    try:
        return _fetch_open_meteo(lat, lon, start, end)
    except (OSError, ValueError):
        import logging
        logging.getLogger(__name__).warning(
            "Open-Meteo unavailable, using synthetic weather for (%s, %s) %s–%s",
            lat, lon, start, end
        )
        return _synthetic_weather(lat, year, start, end)
```

`_synthetic_weather()` 从 `thermanexus/api/routes/optimize.py` 的现有正弦逻辑抽出——不新增实现。`routes/optimize.py` 改为 `from thermanexus.data.weather import load_weather, _synthetic_weather` 替代内联代码。

`__init__.py` 和 `__all__` 追加 `load_weather` 导出。

**L4-2 管线验证**：

更新 `scripts/run_all.py` 或新增验证脚本：`load_weather → PhysicsDemandSource → select_typical_days → assemble_model_input → build_investment_model → solve`。零错误退出。

### 3.6 Layer 5 — PLANNED 原有 Sprint 3 功能

选取对管线跑通有实际影响的 4 项。其余 3 项延后。

**必须做（4 项）**：

| # | 项 | 模块 | 行数 | 设计 |
|---|------|------|------|------|
| L5-1 | 朝向分解 | `physics/building.py` + `config/models.py` | ~50 | `BuildingParams` 新增 10 个可选朝向字段（`wwr_east` 等，None=未启用）。`Building1R1C.solar_gain()` 若任一朝向字段非空则分向计算 `Σ shgc_ori × window_area_ori × I_solar_ori(t)`，否则沿用集总公式 |
| L5-2 | Bischi 环境温度折减 | `physics/heat_source.py` | ~5 | `HeatSource.max_load(T_ambient)` 基类增加线性折减：`max_load * (1 − k * max(0, T_ref − T_ambient))`。`k` 从 `SourceParams` 读取（默认 0） |
| L5-3 | 热源启停约束 | `optimization/constraints/` 新文件 `_min_uptime.py` | ~30 | 软约束——添加 `slack[t]` 变量 + 惩罚项进目标。最小运行时间 `min_up_hours` 从 `SourceParams` 读取 |
| L5-4 | dispatch_variation_penalty | `optimization/objectives.py` | ~20 | `build_cost_objective()` 添加 `penalty * Σ|x_out[t] − x_out[t−1]|` 项。`penalty` 从 `config.optimization` 读取（新增可选字段 `dispatch_variation_penalty: float = 0`） |

**延后（3 项）**：
- `suggest_substation_location()` MST — Sprint 4，不影响 LP 求解
- `PipeDef.transport_delay_h` — Sprint 4，仅长输管线场景
- 泵功耗→电平衡 — Sprint 4，水力校核后才产生

### 3.7 Layer 6 — control/ ONNX 合成 + projection 补齐

**L6-1 C1/C2/C3 ONNX 合成**（~60 行 × 2）：

```python
# thermanexus/control/forecast.py

def _make_dummy_forecast_onnx(output_path: str) -> None:
    """ONNX graph: past_load[1,72] + past_temp[1,72] →
       P10[1,48] = P50*0.8, P50[1,48] = last_48_load*0.95, P90[1,48] = P50*1.2."""
    import onnx
    from onnx import helper, TensorProto
    # 构建 graph: Identity → Slice(last 48) → Mul(0.95) → Split(0.8, 1.0, 1.2)
    ...

def train_tft(config, model_input, output_path, epochs=200):
    """Sprint 3: generate synthetic ONNX for inference path testing.
    Sprint 4: replace with real PyTorch TFT training."""
    _make_dummy_forecast_onnx(output_path)
```

```python
# thermanexus/control/train.py

def _make_dummy_policy_onnx(output_path: str, n_sources: int, n_zones: int) -> None:
    """ONNX graph: state[1, 80] → uniform dispatch[1, n_sources * n_zones]."""
    ...

def train_mpc_policy(config, n_samples=10000, output_path="models/mpc_policy.onnx", epochs=500):
    """Sprint 3: generate synthetic ONNX. Sprint 4: real ResMLP training."""
    n_sources = len(config.technologies.sources)
    n_zones = len(config.spatial.zones)
    _make_dummy_policy_onnx(output_path, n_sources, n_zones)
```

输入输出 shape 从 `LoadForecasterTFT.predict()` 和 `MPCPolicy.predict()` 的现有约定提取——合成模型与推理代码 shape 完全一致，Sprint 4 替换真实训练时零推理代码变更。

`models/` 目录创建 + `.gitkeep`。生成的 .onnx 复制到 `frontend/public/models/`。

**L6-2 C4 projection.py 补全**（~20 行）：

`project_to_feasible()` 微型 LP 追加：
- C3 储热动态：`soc[t+1] = α*soc[t] + β*charge[t] − γ*discharge[t]`，SOC bounds
- C7 舒适约束：`T_indoor[t] ∈ [18, 22]`（1R1C 前向欧拉递推）

不调外部约束工厂——projection LP ~100 vars 不值得走注册表。

### 3.8 Layer 7 — 端到端集成

**验证脚本**：`scripts/run_all.py`（已有，确认可运行并更新调用链）：

```
load_weather(lat, lon, year) → WeatherData
  → PhysicsDemandSource(weather).get_demand(timestamps, zones)
  → select_typical_days(demand_matrix, n_clusters=12)
  → assemble_model_input(config, weather, demand_dict, cluster_result)
  → build_investment_model(config, model_input)
  → solve(model, "cost") → SolveResult
  → schema → JSON → 前端 Dashboard
```

**验收清单**：
1. `uv run python scripts/run_all.py --config config/default-001.json` → 零错误
2. 投资 LP status "optimal"，求解 <20s
3. 运行 LP status "optimal"，求解 <120s
4. `uv run pytest` 全量通过，7 包覆盖率全部达标
5. `uv run ruff check thermanexus/ thermasim/ contracts/` 零错误
6. `cd frontend && npx tsc --noEmit` 零错误
7. `cd frontend && pnpm dev` → 页面不崩溃，Dashboard 渲染 OptimizeResult

## 4. 测试策略

| 包 | 当前覆盖 | 目标 | 补齐手段 |
|------|---------|------|---------|
| data/ | 82.8% | ≥85% | L2-1: +5 tests |
| optimization/ | 86.7% | ≥86% | L5-3/L5-4 新测试 |
| forge/ | 91.6% | ≥91% | L3-1: OSM 路径测试 |
| physics/ | 97.2% | ≥97% | L5-1/L5-2 新测试 |
| analysis/ | 96.3% | ≥96% | — |
| control/ | 63.8% | ≥80% | L6: 合成 ONNX 激活 7 skipped |
| api/ | 0% | ≥60% | L2-2: httpx 集成测试 |

control/ 覆盖提升路径：合成 ONNX 生成 → `pytest.skip()` 条件不再满足 → 7 个现有测试自动激活 ONNX 推理路径 → estimator 直接从 63.8%→80%+。

## 5. 风险与缓解

| 风险 | 可能性 | 缓解 |
|------|--------|------|
| Open-Meteo API 不稳定 | 中 | L4-1 双路径：`_synthetic_weather()` 始终可用 |
| ONNX 合成模型 shape 不匹配 | 低 | 从 `predict()` 方法提取期望 shape 构建 graph |
| HiGHS 在 CI 中不可用 | 低 | 集成测试 `pytest.skip` 当 solver 缺失 |
| Sprint 3 scope 过大 | 中 | Layer 5 已裁剪至 4/7 项；延后 3 项至 Sprint 4 |

---

*Sprint 3 Gap Closure · 设计规格 v1.0 · 2026-06-20*
