# CLAUDE.md — thermanexus/data/

数据管线包——天气、需求生成、聚类、外部数据加载、SCADA 预处理、1R1C 参数标定、持久化、管线编排。本文件是 agent 开发 data/ 模块时的唯一上下文入口。

## 依赖规则

```
data/ 只依赖:
  - contracts/       (Pydantic models + ModelInput dataclass)
  - physics/         (只调 public API: Building1R1C——生成需求时调用)
  - NumPy / pandas / scikit-learn  (数据处理 + KMedoids)
  - 标准库

data/ 禁止导入:
  - optimization/    (数据通过 ModelInput 注入)
  - control/         (数据管线不调 MPC)
  - api/ 或 frontend/
```

## 模块清单

| 模块 | 职责 | 状态 |
|------|------|------|
| `weather.py` | WeatherData + 平面辐照度（Perez/isotropic）+ 度时数 | ✅ 完成（~300 行） |
| `demand.py` | `generate_demand_profiles()` → demand dict——1R1C 稳态逐时 | ✅ 完成（~87 行） |
| `clustering.py` | k-medoids 典型日选取 + 聚类权重（自实现 PAM） | ✅ 完成（~90 行） |
| `io.py` | 外部文件读取（CSV/Parquet）+ SCADA 清洗与 schema 验证 | ✅ 完成（~160 行） |
| `demand_source.py` | DemandSource ABC + 3 实现（physics/historical/hybrid） | ✅ 完成（~197 行） |
| `calibration.py` | 1R1C 参数 LS 标定（合并热损系数 k，≥72h 数据, ΔT ≥ 10°C） | ✅ 完成（~137 行） |
| `persistence.py` | 数据持久化到 `data/derived/{scenario_id}/cache/`——weather.parquet, demand.npz, clusters.json | ✅ 完成（~240 行） |
| `pipeline.py` | 管线编排——`assemble_model_input()` → ModelInput | ✅ 完成（~108 行） |

注：clustering.py 使用自实现 PAM（Partitioning Around Medoids，NumPy + SciPy cdist），因 sklearn_extra 与 Python 3.14 不兼容。

## 公开接口

| 导出符号 | 来源模块 | 消费方 |
|---------|---------|--------|
| `WeatherData` | `thermanexus.data.weather` | pipeline.py, control/（MPC 气象输入） |
| `load_weather(lat, lon, year, ...) → WeatherData` | `thermanexus.data.weather` | pipeline.py, scripts/ |
| `plane_irradiance_auto(GHI, DNI, DHI, ...) → np.ndarray` | `thermanexus.data.weather` | demand.py（朝向分解时） |
| `degree_hours(T_out, T_base) → np.ndarray` | `thermanexus.data.weather` | analysis/ |
| `cooling_hour_mask(timestamps, season_start, season_end, T, *, timestep_indices=None) → np.ndarray` | `thermanexus.data.weather` | orchestration/core/assemble.py、planning.py、demand.py（制冷段小时掩码 1=制冷，0.1.42 去重 4 处重复实现） |
| `generate_demand_profiles(zones, T_out, I_solar, ...) → dict` | `thermanexus.data.demand` | demand_source.py, pipeline.py |
| `select_typical_days(demand, n_clusters) → tuple[list[int], list[float]]` | `thermanexus.data.clustering` | pipeline.py, forge/ |
| `select_typical_days_per_super_zone(model_input, n_clusters) → dict[str, tuple]` | `thermanexus.data.clustering` | Phase 4 三级层次（每 super-zone 独立典型日） |
| `compute_cluster_weights(cluster_sizes) → list[float]` | `thermanexus.data.clustering` | pipeline.py |
| `load_scada_csv(path) → pd.DataFrame` | `thermanexus.data.io` | demand_source.py |
| `load_scada_parquet(path) → pd.DataFrame` | `thermanexus.data.io` | demand_source.py |
| `clean_scada_data(df) → pd.DataFrame` | `thermanexus.data.io` | demand_source.py |
| `validate_scada_schema(df, columns) → list[str]` | `thermanexus.data.io` | demand_source.py |
| `DemandSource` (ABC) | `thermanexus.data.demand_source` | pipeline.py（三选一构造） |
| `PhysicsDemandSource(weather_data)` | `thermanexus.data.demand_source` | pipeline.py |
| `HistoricalDemandSource(file_path)` | `thermanexus.data.demand_source` | pipeline.py |
| `HybridDemandSource(file_path, prior)` | `thermanexus.data.demand_source` | pipeline.py |
| `calibrate_building_params(T_out, I_solar, Q_measured, prior, ...) → BuildingParams` | `thermanexus.data.calibration` | HybridDemandSource |
| `save_weather(weather, ...) → Path` | `thermanexus.data.persistence` | pipeline.py, scripts/ |
| `load_weather_cache(scenario_id, ...) → WeatherData\|None` | `thermanexus.data.persistence` | pipeline.py, scripts/ |
| `save_demand(demand_dict, zone_ids, ...) → Path` | `thermanexus.data.persistence` | pipeline.py |
| `load_demand_cache(scenario_id, zone_ids, ...) → dict\|None` | `thermanexus.data.persistence` | pipeline.py |
| `save_clusters(medoids, weights, ...) → Path` | `thermanexus.data.persistence` | pipeline.py |
| `load_clusters_cache(scenario_id, n_clusters) → tuple\|None` | `thermanexus.data.persistence` | pipeline.py |
| `save_model_input(mi, scenario_id, ...) → Path` | `thermanexus.data.persistence` | pipeline.py, scripts/ |
| `assemble_model_input(config, weather, demand_dict, ...) → ModelInput` | `thermanexus.data.pipeline` | api/, scripts/（编排层唯一入口） |

## 持久化约定

缓存目录：`data/derived/{scenario_id}/cache/`（通过 `thermanexus.data.paths.cache_dir()` 定位）。文件：

| 文件 | 格式 | 缓存键 |
|------|------|--------|
| `weather_{hash}.parquet` | Parquet | (lat, lon, year, season_start, season_end) |
| `demand.npz` / `demand_k{n}.npz` | NumPy | zone_ids 一致性校验 |
| `clusters_k{n}.json` | JSON | n_clusters 一致性校验 |
| `model_input_{suffix}.npz` | NumPy | 调试/回放用 |

> 路径辅助函数统一在 `thermanexus.data.paths` 中：`scenario_path()`、`scenario_dir()`、`cache_dir()`、`runs_dir()`、`run_dir()`。

## 上下文引用

- 全局约定 → [CLAUDE.md](../../CLAUDE.md)（Layer 0）
- contracts → [contracts/CLAUDE.md](../../contracts/CLAUDE.md)
- physics → [thermanexus/physics/CLAUDE.md](../physics/CLAUDE.md)
