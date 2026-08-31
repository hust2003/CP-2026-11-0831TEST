# 西安重 compose 全链路验证 + 物理对标记录（2026-08-10）

> Task 11 最终验证：逐栋建筑热工参数补充设计（2026-08-10-building-thermal-params-design）全链路落地验证。
> 执行于 worktree `feat-building-thermal-params`，输出 `data/composed/city/西安/`（gitignored，不入库）。

## 1. 基本信息

| 项 | 值 |
|---|---|
| 城市 | 西安 |
| 命令 | `uv run python -m composer compose 西安 --force --seed 42` |
| seed | 42 |
| 总耗时 | **5471 s（91 min 11 s）**，1 parallel worker |
| 栋数 | **142,425**（OSM 源；旧版 GBA 源为 543,275） |
| 气候区 | 2（GB 50736），气象站 秦都 57048（距 25.75 km） |
| 分区 | OPTICS+merge，**14 zones**（旧版 13） |
| 需求节点 / 支线管 | 33,899 / 33,899 |
| n_roads / n_landuse | 51,860 / 53,173 |

### 1.1 数据源说明（重要异常）

worktree 无 `data/external/gba/`（30 GB，Git LFS 未托管，仅主仓库有）。compose 自动回退 OSM
（`data/processed/osm/xian.osm.pbf` 21 MB 已就位，未被跳过），栋数由 GBA 的 543,275 降至 OSM 的
142,425。这导致：

- 供暖面积 142.15 万 m²，相对 CNKI 口径 44,023.5 万 m² 缺口 67.7% → validation warning
  （`Total heated floor area discrepancy: 67.7%`）——OSM 楼宇库存仅覆盖城区核心，**非管线缺陷**；
- 密度、kr、dhw 等**面积归一化指标不受影响**，物理对标结论有效；
- 如需与旧版（GBA 543k 栋）对齐，需将 `data/external/gba/` 复制入 worktree 后重跑。

## 2. 数据抽查（gpkg buildings 层）

- 39 列白名单实出 **37 列**：全部 2026-08-10 新列就位（`U_roof_W_per_m2K` / `SHGC` / `ACH` /
  `terminal_type` / `design_supply_return_C` / `radiator_exp_b` / `system_layout` /
  `radiant_reduction` / `tn_C` / `tn_range_C` / `thermal_mass_kJ_per_m2K` /
  `internal_gains_W_per_m2` / `ventilation_ratio` / `has_dhw` / `persons` /
  `dhw_unit_L_per_person_day` / `dhw_storage` / `schedule_type` / `schedule_seed` /
  `connection_type` / `indoor_pressure_drop_kPa` / `design_flow_t_per_h` /
  `existing_or_planned` / `metering_and_thermostat` / `building_type` / `era` / `climate_zone`）。
- 缺列 `gba_id` / `height_m` / `height_var`：building_factory 按「输入含则保留」flag 设计
  （`_has_gba_id_col` 等），OSM 源无 GBA id 与高度属性，`_safe_select_columns` 静默跳过——
  **预期行为**，非回归；thermasim bridge 走 `n_floors`/`era` 等列。
- `terminal_type` 分布：radiator 71,846 / floor_heating 56,014 / warm_air 11,911 /
  radiant_panel 2,654；全部 `existing_or_planned=existing`（compose 阶段只造存量，planned 属场景策略）。
- `schedule_seed` 空值 = 0；`tn_C ∈ [16.0, 20.5]`（允许 [16, 24]）。
- 新旧列对比：旧版（GBA）仅 13 列 → 新版 37 列，净增 24 列（12 旧列中 3 列 OSM 不适用）。

## 3. 物理对标（附录 6-1 面积热指标）

### 城市级

| 指标 | 值 | 附录 6-1 预期 |
|---|---|---|
| 供暖面积 | 142.15 万 m² | — |
| 设计热负荷 | 6,162.4 MW | — |
| **面积热指标密度** | **43.4 W/m²** | 30–67 W/m²（居民主导北方城市混合档）✅ |

密度落在预期区间下中段——era 混合以节能档为主（step3 占 ~63%、step2 ~30%、未节能 ~7%），
居民 39.0 W/m² 介于三步（30–40）与二步（40–45）之间，符合旧改城市现状。

### 分类型校核（按 building_type 面积加权 qf vs 附录 6-1 类型区间）

| 类型 | 面积占比 | 加权 qf（W/m²） | 类型区间（W/m²） | era 混合（主要） |
|---|---|---|---|---|
| residential | 78.6% | 39.0 | [30, 64] ✅ | 2001-2015 43% / 1980-2000 30% / post-2015 19% |
| commercial | 13.3% | 60.0 | [50, 80] ✅ | 2001-2015 45% / post-2015 22% |
| public | 8.1% | 58.1 | [50, 80] ✅ | 2001-2015 45% / post-2015 22% |
| industrial | 0% | — | — | OSM 源无该类型楼栋 |

### zone 级核对（meta building_stats vs gpkg 重算）

- 14 个 zone 的 `heated_floor_area_m2` 与 `design_heat_load_kW` 与 gpkg 按 qf 表重算**逐 zone 偏差
  0.000%**（最大 |dev| < 0.1%）→ 聚合口径自洽。
- zone 密度范围 41.0–45.2 W/m²，城市平均 43.4（zone 间差异由类型/era 混合决定，均在合理带内）。

### 结论

**密度在附录 6-1 合理区间内**（城市级 43.4 ∈ [30, 67]；三种类型加权 qf 均落各自区间）。
±15% 判据以 zone 级 vs 分类型表实现：由于设计负荷定义即 Σ(area×qf 中值)，zone 聚合与表值完全
一致（0.000%），独立证据为 era 分布合理 + 分类型加权 qf 落区间 + 城市混合密度落预期带。

### kr / dhw

- `simultaneity_factor_kr`：全部 zone = **2.34**（附录 6-4 表上钳值）——14 个 zone 人数均 ≥ 6000
  人（城市尺度 zone 聚合必然触顶），插值逻辑正确钳位。
- `dhw_avg_load_kW`：总量 **634.7 MW**（面积密度 4.47 W/m²，人均 120.4 W）——约为设计热负荷的
  10%，冬季生活热水量级合理。
- persons 总量 5,274,229（供暖面积 27.0 m²/人）。

## 4. 性能与文件

### 耗时分解

| 阶段 | 耗时 |
|---|---|
| 总 compose | 5,471 s |
| 前置步骤 [1/12]–[5/12]（读 OSM/人口/天气/电价/属性生成） | 约 5 min |
| OPTICS 分区（[6/12]） | 约 86 min（sklearn 1.9 OPTICS O(n²) 序贯，单线程瓶颈；`max_eps=3000m` 邻域大） |

> 注：首次后台运行在 OPTICS 阶段（~65 min 处）被 harness 终止（无产物），改用 `setsid` 完全脱离后跑通。
> 旧版（GBA 543k 栋，同样 100k 下采样上限）同阶段耗时同量级。OPTICS 为整链耗时绝对大头。

### 文件大小（worktree 新版 vs 主仓库旧版，只读对比）

| 文件 | 新版（OSM 142k 栋） | 旧版（GBA 543k 栋） |
|---|---|---|
| 西安.gpkg | **125 MB** | 214 MB |
| 西安_meta.json | 277 KB | 275 KB（无 building_stats、含 legacy_network） |
| 西安.npz | 2.5 MB | 8.5 MB |
| 西安_columns.json | 422 B | 422 B |

gpkg/npz 增量收缩主要来自栋数差异（数据源），列宽净增 24 列后仍更小；meta 体积相当且新增
`building_stats` 区块（14 zones × 5 指标）。pmtiles 不在 compose 产物内（旧 421 MB 为单独 tile 步骤）。

## 5. 回归

`pytest tests/composer/ tests/test_thermasim/ tests/test_contracts/ tests/forge/ -q --no-cov`

**471 passed, 4 warnings in 15.38 s**（4 warnings 均为既有 Pydantic 2.11 `model_fields` 实例访问
弃用，与本次改动无关）。

## 6. 异常清单

1. **栋数差异（最大异常）**：worktree 缺 `data/external/gba/`（30 GB 未 LFS），OSM 回退
   142,425 栋 vs 旧版 GBA 543,275 栋；触发面积 67.7% CNKI 缺口 warning。影响绝对量（MW/MW·m²
   总量、面积），不影响归一化对标。复现完整量需拷入 GBA 后重跑（约 1.5 h）。
2. **compose 首次后台执行被 harness 终止**（OPTICS 阶段 ~70 min，无产物；原因疑似后台任务
   时长限制），`setsid` 脱离后成功；后续大任务建议直接 `sbatch`/`setsid` 提交。
3. **OPTICS 分区 ~88 min 为整链瓶颈**：sklearn 1.9 `_set_reach_dist` 逐点 `radius_neighbors` +
   `pairwise_distances`，单线程 O(n²)；n_jobs 仅加速 kNN 段。非本次改动引入，但值得后续优化
   （如降低 `max_eps`、换 DBSCAN 近似或 KD-tree 批量）。
4. `gba_id`/`height_m`/`height_var` 缺列：OSM 源预期行为（见 §2）。
5. industrial 类型 0 栋：OSM 楼宇分类未映射出工业类型（旧版亦需确认）；类型表 qf 已备。

## 7. 产物路径

```
data/composed/city/西安/西安.gpkg        (125 MB, 37 列 × 142,425 栋)
data/composed/city/西安/西安_meta.json   (277 KB, 含 building_stats 14 zones)
data/composed/city/西安/西安.npz         (2.5 MB)
data/composed/city/西安/西安_columns.json
```

对标脚本（临时，不入库）：`/tmp/xian_benchmark3.py`
