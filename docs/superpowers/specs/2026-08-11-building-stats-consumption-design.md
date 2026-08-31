# 优化层二期：building_stats 消费（npz 逐栋数组 + 跨源负荷校验报告）

> Status: **Design（待实现）** · Date: 2026-08-11 · 上游：2026-08-10-building-thermal-params-design.md（spec §4.2 扩展点）

## 1. 背景与目标

逐栋建筑热工参数（0.1.42）已落 gpkg 39 列 + meta building_stats zone 聚合；优化层零改动。本批把 building_stats 从"预备数据"变为"被消费的证据"：

1. **逐栋数组落 npz**（spec §4.2 既定扩展点）：`design_heat_load_kW` / `dhw_avg_load_kW` / `persons`——楼宇级物理差异进入优化输入链（赛题评审："仿真精度下沉至小区级乃至楼宇级，能够识别建筑物理特性差异"）。
2. **跨源负荷校验报告**：qf 静态设计负荷（附录 6-1）vs 1R1C 物理需求曲线（独立来源）逐 zone / 按 building_type 对比——正面回应讲座（胡景童）"不能按最高负荷直接取值，应体现各类建筑的负荷特性"，为研究报告提供规划方法学实证（含按类型负荷持续曲线图）。

**范围边界（明确不做）**：LP 公式零改动；gpkg 列零改动（39 列不变）；forge 装配零改动（校验不进 forge/scenario_builder，折叠进报告脚本）；DHW 不进 LP 源侧（回水混合物理通道未建）；C1 容量不改 qf 口径（静态值容量对气候失敏，讲座方法论反对）。

## 2. 数据层：npz 逐栋数组

### 2.1 数组定义（与 `_compute_building_stats` 完全同口径，保证 zone 和自洽）

在 `composer/matrix_writer.py::write_matrices` 与 `composer/pipeline.py::_write_matrices` 增加 3 个逐栋数组（行序与既有数组一致，N = 建筑数）：

| 数组 | dtype | 口径（heated 栋） | 非 heated 栋 |
|---|---|---|---|
| `design_heat_load_kW` | float32 [N] | `qf(building_type, era节能等级) × floor_area_m2 / 1000` | 0 |
| `dhw_avg_load_kW` | float32 [N] | heated 且 `has_dhw`：`0.001163 × persons × dhw_unit_L_per_person_day × (dhw_tr_C − dhw_tl_winter_C) / dhw_T_h`（默认 60/5/24） | 0 |
| `persons` | float32 [N] | 直取 `persons` 列，**NaN → 0 显式填充** | 0 |

persons 列含 None 行的处理与 `_compute_building_stats` **完全一致**（同一输入列、同一回退语义）。**NaN 必须显式填充 0**：stats 侧 pandas `sum()` 默认 skipna（None 跳过），而 npz 侧 float32 数组一旦含 NaN，zone 求和即 NaN → 自洽断言必败。自洽测试须构造含 None 行的用例覆盖。

口径细节（与 `_compute_building_stats` 逐条对齐）：
- qf 查表：`composer/constants.py` 的 `QF_BY_TYPE_W_PER_M2` + `ERA_TO_ENERGY_LEVEL`（未知 era 回退 `no_retrofit` 保守档）；未知 building_type 与 stats 同语义（KeyError，数据 bug 快速失败）
- DHW 常量取 `_compute_building_stats` 默认 kwargs（tr=60、tl=5、T=24）——dhw_T_h 等不走 CLI，本期保持默认（细化 T 属 P2 延后项）
- 向量化实现（分组查表 + numpy 乘加，参考 Step 6 向量化模式；543k 栋 < 1s）
- **zone 和自洽判据**：npz 数组按 zone 求和（float32 累加）与 meta building_stats（float64 舍入 2/3 位小数）比对，相对偏差 ≤ 0.01% + 绝对 0.05 kW——测试与报告脚本双断言

### 2.2 ComposeOutput 声明（`thermanexus/forge/compose_output.py`）

- `OPTIONAL_NPZ_KEYS` 增加 `{"design_heat_load_kW", "dhw_avg_load_kW", "persons"}`——**OPTIONAL**：旧 npz（本批之前 compose 的 8 城）缺数组不炸
- dataclass 增加 3 字段：`design_heat_load_kW: np.ndarray | None = None` 等——跟随既有 `demand_node_id` 的加载模式（缺失 → None）
- 依赖规则不变：composer 零 import thermanexus；forge 仅新增可选键读取

### 2.3 npz 增量重生成（`scripts/regen_npz.py`）

- 用途：代码落盘后既有城市 npz 缺新数组；全量 `compose --force` 1.5h/城（OPTICS 瓶颈），npz 重生成分钟级
- 实现：geopandas 读 `data/composed/city/{city}/{city}.gpkg` → 调 `composer.pipeline._write_matrices(out_dir, city, buildings)`（rng=None）
- CLI：`PYTHONPATH=. uv run python scripts/regen_npz.py 西安`（`--all` 可选，默认当前城）
- 定位：**数据修复工具**，不参与正常 compose 流程；重生成后 zone 和自洽由报告脚本断言

## 3. 分析层：跨源负荷校验（`thermanexus/analysis/building_load_validation.py`）

纯函数模块（依赖规则：analysis/ 仅依赖 config/；数据进、数字出；零 pyomo 引用）。

### 3.1 输入

- `building_stats: dict`（meta 块：design_heat_load_kW / dhw_avg_load_kW / persons / heated_floor_area_m2 / simultaneity_factor_kr，键 `zone_<id>`）
- 逐 zone 全季物理需求曲线 `zone_demand_kw: dict[str, np.ndarray]`（供暖季逐时 kW，脚本层由 demand 链生成）
- 按类型需求曲线 `type_demand_kw: dict[str, np.ndarray]`（脚本层生成，见 §3.3）
- 逐栋数组（npz：design_heat_load_kW / persons / floor_area / zone_id）+ **building_type/era 字符串列由脚本从 gpkg 读取**（npz 仅有 archetype_idx int8，无字符串列；脚本复用 regen_npz 的 gpkg 读法，按 `composer/pipeline.py` 的 type_map/era_map 解码或直接取列）
- 附录 6-1 类型区间 `type_interval_W_per_m2: dict[str, tuple[float, float]]`——**脚本层传入**；**来源锚定对标文档（`docs/2026-08-10-xian-recompose-benchmark.md` §3 的类型区间）**，不用 qf 表 min/max（两者不一致：qf 表 residential 35–61 vs 附录 [30,64]）——报告判据以附录 6-1 为口径，qf 表仅作内部参考。analysis 模块不得 import composer（依赖规则）
- archetype → building_type 映射 `archetype_to_building_type: dict[str, str]`——脚本层传入。ARCHETYPES 键（residential_heavy/residential_light/commercial/industrial/southern_*）与 composer 四类型（residential/commercial/industrial/public）**非一一对应**；public 无独立物理原型（forge `_map_building_type` 映射到 commercial）——报告按映射聚合，**public 口径注记进 caveats**（静态侧可独立统计，动态侧并入 commercial 原型）

### 3.2 输出（报告 dict，JSON 可序列化）

```
{
  "city": str,
  "zone_comparison": [  # 逐 zone
    {"zone_id", "design_heat_load_kW", "physics_peak_kW",
     "ratio_static_over_dynamic", "deviation_pct"}],
  "type_comparison": [  # 按 building_type（经 archetype_to_building_type 聚合）
    {"building_type", "area_weighted_qf_W_per_m2", "type_interval_W_per_m2"(附录6-1),
     "physics_peak_qf_W_per_m2"(类型峰值/面积), "peak_hour"（曲线形状特征）}],
  "city_summary": {"design_heat_load_kW", "physics_peak_kW", "density_W_per_m2",
                   "ratio_static_over_dynamic", "zone_consistency_max_dev_pct"},
  "caveats": [...]   # 口径注记（静态 vs 动态定义差异、5% 管网损失、public 映射等）
}
```

口径统一：`physics_peak_qf_W_per_m2` 分母与静态侧一致——**heated-only 面积**（类型峰值 kW / 该类型 heated 面积），非 heated 面积不计入分母。

### 3.3 按类型需求曲线的来源（唯一 demand 链触碰点）

`thermanexus/data/demand.py` 新增独立函数 `generate_type_demand_profiles(zones, T_out, I_solar, **kwargs) -> dict[str, np.ndarray]`：对每个类型（`ARCHETYPES` 键：residential_heavy/residential_light/commercial/industrial/southern_*）构造仅含该类型 ref 的 zone 副本（Pydantic `model_copy`），复用 `generate_demand_profiles` 分类型调用后跨 zone 累加——**不改动 `generate_demand_profiles` 本体**（零位级风险，实现优于 spec 初稿的 `type_breakdown` 参数方案，见计划偏差注记）。类型→composer 四类型映射由调用方负责。

## 4. 报告脚本（`scripts/building_load_validation.py`）

编排层（脚本），职责：
1. 载入 composer 输出（npz + meta）与**当前 compose 输出的场景装配**——**zone 对齐硬约束**：`build_scenario_from_composer`（标准装配，脚本层调用现有 forge 构建器，零 forge 代码改动）基于**当前** compose 输出重建场景，并**断言 npz/meta 的 zone 集合与场景 zone 集合一致，不一致即 raise**。不得复用旧 54-zone 场景（如 `xian-54-001`，与重 compose 后 zone 数不匹配，join 必败）
2. 需求生成**直调** `load_weather` + `generate_demand_profiles`（供暖季全季 3648h 时序，复用 `run_xian54_full_season.py` 的机制但显式走天气/需求两级，不走 LP 管线）——按类型曲线用 `generate_type_demand_profiles`（与 zone 需求同参数调用）
3. **自洽断言**：npz zone 和 vs meta building_stats（§2.1 判据），不满足 → `raise`（比 forge 警告更强的失败语义；校验折叠进脚本层的理由）
4. 调 analysis 纯函数（传入类型区间、archetype 映射、gpkg 类型列）→ 报告 dict + markdown 渲染
5. 输出（文件名沿用既有罗马化惯例，对标 `docs/2026-08-10-xian-recompose-benchmark.md`）：
   - 报告 `docs/2026-08-11-xian-building-load-validation.md`
   - JSON `data/derived/building-load-validation-xian.json`
   - 图（matplotlib，脚本层出图）：按类型负荷持续曲线（讲座证据主图）、zone 静态/动态峰值对比柱状图 → `docs/deliverables/figures/building-load-*.png`（供 report.md / PPT）
6. CLI：`PYTHONPATH=. uv run python scripts/building_load_validation.py xian`（城市参数支持中文/罗马化，内部统一）

## 5. 验证计划

| 层 | 测试 | 判据 |
|---|---|---|
| composer | `write_matrices` 产出 3 新数组；zone 和 vs `_compute_building_stats` | 自洽 ≤0.01% + 0.05 kW |
| composer | 未知 era 回退 / 非 heated 置 0 / has_dhw 过滤 | 与 stats 逐 zone 一致 |
| forge | ComposeOutput 加载含新键 npz → 字段填充；缺键 → None 不炸 | 无异常 |
| demand | `generate_type_demand_profiles` 跨类型求和 == 聚合曲线（rtol=1e-12）；`generate_demand_profiles` 本体位级不变（既有测试守护） | 求和恒等断言 |
| analysis | 合成输入（2 zone 已知数）→ 预期比值/偏差 | 数值断言 |
| 集成 | 西安 regen_npz + 报告脚本 | zone 自洽、类型 qf 落附录区间、密度对齐 43.4 W/m² |

工程纪律：ruff + mypy `--strict` + pytest `--cov-fail-under=80`；版本 0.1.42 → **0.1.43**（pyproject/frontend/package.json/uv.lock 四处）；spec §4.2"本期保持不动"→ 已实现注记同步；composer/CLAUDE.md npz 键清单 + DOCMAP 同步。

## 6. 实施顺序（供 writing-plans 展开）

1. composer：`_write_matrices` + `matrix_writer` 加数组（向量化）+ 测试
2. forge：ComposeOutput OPTIONAL 键 + 字段 + 测试
3. demand：`generate_type_demand_profiles` 新函数 + 求和恒等测试（已完成）
4. analysis：纯函数 + 测试
5. scripts：`regen_npz.py` + `building_load_validation.py`（含自洽断言与出图）
6. 集成：西安 regen + 报告跑通 → 数据核对 → 文档同步（spec/CLAUDE.md/DOCMAP/版本）
