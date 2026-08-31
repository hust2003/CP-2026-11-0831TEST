# 逐栋建筑热工参数补充设计（composer 全链路）

**日期**: 2026-08-10
**状态**: 已批准（brainstorming 五节）+ 审阅修订版（subagent 审阅 3 阻塞项 + 若干中低项已修正）
**范围**: composer 逐栋输出 → contracts → thermasim 仿真接入 → forge/scenario 预备 → 前端展示

## 1. 背景与目标

赛题（CP-202611 揭榜挂帅）评审要求"仿真精度下沉至小区级乃至楼宇级，能够识别建筑物理特性差异，并验证在动态运行调度阶段供需匹配的精准度"。

现状缺口（已核实，subagent 逐条对照源码）：

- composer 的 `building_factory.py` 为每栋生成 `U_wall/U_roof/SHGC/ACH` 四参数，但 gpkg 只落 `U_wall_W_per_m2K`（`gpkg_writer.py:19-35`）；`U_roof/SHGC/ACH` 未落盘
- thermasim 的 `composer_bridge.py` 已映射 `U_roof/SHGC/ACH/climate_zone` 列，但 gpkg 无此列 → 仿真一直在吃默认值（0.5/0.5/0.5）
- **更深缺口（审阅发现）**：`_COLUMN_MAP` 还映射 `building_type`/`era`，而 gpkg 只有 `building_type_idx`/`era_idx` → 仿真全员 `building_type="residential"`、`era=None`，2R1C 的 wwr/内热/设定温度全按住宅取值。本次顺带修复（见 §4.1）
- 优化层（thermanexus LP）与仿真层只消费 `archetype_idx` 查表值，逐栋 ±10% 噪声未进入任何计算
- 缺少末端类型、时段需求（occupancy/DHW）、热水供应、设计供回水温度、建筑入口水力学等教材定义的建筑级参数

本设计依据《供热工程》教材 17 章通读（第 1/6 章全文 + 第 2-17 章并行精读）梳理参数，补齐全链路。

## 2. 决策记录

| 决策点 | 结论 |
|---|---|
| 消费方 | 全链路：仿真（动态 profile）+ 优化（静态指标预备）+ 前端展示 |
| 优化层 | **本期不改 LP 公式**；composer 为未来优化层预备（gpkg 全列 + meta.json 聚合统计 + npz 扩展点文档化） |
| 时变 profile 存法 | 类型级基准曲线 + 逐栋随机扰动（独立曲线数据量不现实；纯类型级表达力不足） |
| 扰动实现 | **seed + 标签**，加载时确定性重建（不落盘逐时曲线） |
| 静态 vs 时变 | 静态参数存值（主 rng 生成落盘）；时变曲线存 seed（重建生成） |
| 生成器位置 | `contracts/schedule.py` 纯函数模块，composer 与 thermasim 共享（fingerprint.py 先例，合规） |

## 3. 逐栋参数清单

### 3.1 本期必做（Tier 1）

**A. 围护结构补全**（已生成，补落盘）

| 字段 | 单位 | 来源 |
|---|---|---|
| `U_roof_W_per_m2K` | W/(m²·K) | 已有生成，gpkg 补列 |
| `SHGC` | — | 已有生成，gpkg 补列 |
| `ACH` | h⁻¹ | 已有生成，gpkg 补列 |

**B. 末端系统**（§2-3 章核心新增）

| 字段 | 取值 | 依据 |
|---|---|---|
| `terminal_type` | 散热器(铸铁/钢制) / 地暖 / 辐射板 / 暖风机 / 电采暖 | §2 引言 |
| `design_supply_return_C` | 散热器 95/70·85/60·75/50（按年代节能等级）；地暖 45/35 | §2-3 引言 |
| `radiator_exp_b` | 散热器指数 b（缺省 0.3，K=a·Δt^b） | §2 式 2-4 |
| `system_layout` | 单管/双管、分户/大采暖 | §3 式 3-10 |
| `radiant_reduction` | 地暖/辐射板 φ=0.8~0.9 负荷修正 | §2 式 2-21 |

**C. 热特性增强**

| 字段 | 取值 | 依据 |
|---|---|---|
| `tn_C` | 严寒寒冷 18~24 / 夏热冬冷 16~22，按类型 | §1.2.1、§11.2 |
| `tn_range_C` | 室温允许波动（基准 ±2，MPC 可调空间） | §17 |
| `thermal_mass_kJ_per_m2K` | 类型×年代查表 + ±10% 微扰 | §1.2 热惰性 |
| `internal_gains_W_per_m2` | 类型级基准 + 微扰 | §1.1 自由热 |
| `ventilation_ratio` | 公共/商业/学校 0.3~0.5；住宅/工业 0 | §6.1 式 6-4 |

**D. 热水供应**（§6.1 + 附录 6-2/6-3）

| 字段 | 取值 | 依据 |
|---|---|---|
| `has_dhw` | 工业 False，其余 True | §6.1 三 |
| `persons` | floor_area × 类型级人均面积 | §6.1 m 值 |
| `dhw_unit_L_per_person_day` | 类型区间随机（住宅 40~80 等） | 附录 6-2 |
| `dhw_storage` | bool：有无储水箱 → 有：按平均小时量；无：按最大小时量（×小时变化系数 k_r）折算设计负荷 | §6.1、§9.2 |

**E. 时段需求**

| 字段 | 说明 |
|---|---|
| `schedule_type` | 6 类：`residential_24h` / `office` / `commercial` / `school` / `industrial_shift` / `public_24h` |
| `schedule_seed` | uint32 逐栋种子 → 确定性重建 occupancy + DHW 小时系数曲线 |

**building_type → schedule_type 映射**（审阅补充的指派规则）：residential→`residential_24h`；industrial→`industrial_shift`；commercial→`commercial`；public 按 OSM 提示标签细分——`amenity=school`→`school`、`amenity=office`/`government`→`office`、其余（医院/体育/其他公共）→`public_24h`。无提示标签的 public 默认 `public_24h`。

**质调节 6 参数（不新增列，由既有字段推导）**：t_n=tn_C（C 类）、t_w'=城市级 xauat 设计参数（`OutdoorDesignParams.temper_win_air_ct_48h`，已有）、b=radiator_exp_b（B 类）、Δt_s'/Δt_j'←design_supply_return_C 解析（B 类）、连接方式←connection_type（F 类）。推导函数 `quality_adjust_curve` 放 contracts/schedule.py，生成 t_g(t_w) 曲线（§11 式 11-16/17/22/47）。

**F. 水力学/建筑入口**（§4、9-10 章）

| 字段 | 取值 | 依据 |
|---|---|---|
| `connection_type` | 直接 / 水喷射器 / 混合水泵 / 间接换热 | §8.1、§9.4 |
| `indoor_pressure_drop_kPa` | 传统 10~20、分户 20~50（+10% 附加值） | §4 第三节 |
| `design_flow_t_per_h` | 热水 =0.86·Q/Δt；蒸汽 =3.6·Q/r | §4 式 4-37、§5 式 5-1 |

**G. 场景/策略**（§16-17 章）

| 字段 | 说明 |
|---|---|
| `existing_or_planned` | 按 `source` 列推断（取值：gba/osm_transfer→`existing`；osm 视城市既有/新建配置，默认 `existing`；synthetic/virtual→`planned`），对应赛题存量重构 vs 新建场景 |
| `metering_and_thermostat` | 分户计量/温控阀 → 量调节可行性（布尔） |

### 3.2 预留字段（contracts 注释 + 文档说明，本期不生成）

- **蒸汽侧**：`steam_user`、蒸汽压力等级（§5/13 章——民用不用蒸汽，工业建筑才用）
- **热源可用性标签**（§7-8 章——逐栋可接热泵/电锅炉集合，为 LP"可选热源集合"预备）
- **逐层水温剖面**（单管系统式 3-10，楼层级粒度，未来启用）
- **`radiator_pressure_limit_MPa`**（铸铁 0.5/钢制 0.8，高层分区判断——仿真与优化均无垂直分区模型，本期无消费方，降级预留）
- **`reliability_grade`**（供热可靠性等级——系统/管网级属性，逐栋语义错位，从本期删除，由 legacy 级承担）

## 4. 数据流与输出格式

三个输出载体各司其职：

### 4.1 gpkg buildings 层（仿真 + 前端）— 新增 24 列（21 新增生成 + 3 已有补落盘）

Tier 1 字段落 gpkg（A:3 + B:5 + C:5 + D:4 + E:2 + F:3 + G:2 = 24 列）。组合值字段（`design_supply_return_C` 的 "95/70"、枚举标签）以 TEXT 列存储（现有 `source`/`gba_id` TEXT 列先例，pyogrio 正常）。

**顺带修复（审阅发现，零成本）**：`building_type`/`era`/`climate_zone` 三列加入 `_BUILDING_COLUMNS_FRONTEND`（gdf 本有这些列，`building_factory.py:895-906`），消除 thermasim bridge 的类型/年代默认值失真。

### 4.2 npz 矩阵（forge/优化层）— 本期保持不动

> 2026-08-11 已实现：npz 增加 design_heat_load_kW / dhw_avg_load_kW / persons（见 2026-08-11-building-stats-consumption-design.md）

npz 现有 **6 个必写数组**（centroids/archetype_idx/floor_area/footprint_area/is_heated/zone_id）+ 3 个可选 connector 映射列（demand_node_id/road_segment_id/fraction_along），forge 的 REQUIRED_NPZ_KEYS 同。本期不加数组。**扩展点**：未来优化层接入时在 `_write_matrices`（pipeline.py:154 wrapper）加几行"列 → 数组"导出（如 `design_heat_load_kW`、`dhw_avg_load_kW`、`persons`），forge 的 `compose_output.py` 同步声明。本期已把数据落在 gpkg 列，未来导出成本极低。

### 4.3 meta.json — 新增 `building_stats` 区块（为优化层预备）

按 zone 聚合静态指标（开发期中间形态，LP 公式原型验证 + 校准 + 报告引用），与现有可选块（zone_partition/zone_stats/system_params）模式兼容：

```json
{
  "building_stats": {
    "design_heat_load_kW": {"zone_0": 18324.5, "..."},
    "dhw_avg_load_kW": {...},
    "persons": {...},
    "simultaneity_factor_kr": {...},
    "heated_floor_area_m2": {...}
  }
}
```

- `design_heat_load_kW` = Σ(floor_area × qf)，**qf 按 building_type 分类型查附录 6-1 全表**（审阅修正：原用居住档会低估商业/公共 30~100%，与物理对标测试冲突）：

| 建筑类型 | 未节能 | 二步节能 | 三步节能 |
|---|---|---|---|
| residential | 58~64 | 40~45 | 30~40 |
| 学校/办公 | 60~80 | 50~70 | 45~60 |
| 商店/商业 | 65~80 | 55~70 | 50~65 |
| 医院/公共 | 65~80 | 55~70 | 50~60 |
| 工业(厂房) | 缺表，用 60~80 近似 | 50~70 | 45~60 |

  节能等级按 era 联动：pre-1980→未节能、1980-2000→二步、2001+→三步。qf 表进 `contracts/` 或 `composer/constants.py`。注意附录 6-1 已含 ~5% 管网热损失，zone 聚合**不再重复加**损失。qf 取值取区间中值。
- `dhw_avg_load_kW` = Σ 0.001163·m·v·(tr−tl)/T 逐栋（§6.1 式 6-5），其中 **T 按建筑类型取附录 6-2"使用时间"列**（住宅 24h、办公 8~10h、旅馆 24h 等）；tr=60°C，tl=冬季冷水温度（气候区查表）
- `simultaneity_factor_kr`：按附录 6-4 随人数 m 查表（住宅 m≤100→5.12 … ≥6000→2.34），zone 级按该 zone 总人数插值取用

### 4.4 生成器位置：contracts/schedule.py（纯函数，零项目依赖）

```python
def occupancy_curve(schedule_type: str, season: str, weekday: bool, seed: int) -> np.ndarray  # 24h [0,1]
def dhw_hourly_factor(schedule_type: str, seed: int) -> np.ndarray                             # 24h，Σ=24（mean≈1），教材图 6-1 双峰；weekday 缩放由调用方在日总量层用 WEEKEND_FACTOR
def quality_adjust_curve(tn: float, tw_prime: float, b: float, dt_s: float, dt_j: float,
                         connection: str) -> Callable[[float], float]                          # t_g(t_w)，mypy --strict 显式注解
def parse_design_temps(design_supply_return_C: str) -> tuple[float, float]                    # "95/70" → (95, 70)
```

`season`/`weekday` 由仿真侧传入（落盘字段只有 schedule_type + schedule_seed）。composer 生成 seed 时调用验证；thermasim 加载时同函数重建。**数据量估算**：西安 54.3 万栋 × 24 新列 ≈ gpkg +15~30 MB（TEXT 列按占比）；seed int32 × 4B ≈ 2 MB。

## 5. 扰动机制与确定性

- **静态参数存值**：`thermal_mass`/`internal_gains`/`ventilation_ratio`/`dhw_unit` 微扰由主 rng 生成直接落盘，可复现性由 compose `--seed` 保证
- **时变曲线存 seed**：`schedule_seed`（int32）落盘；重建 = 基础 profile × (1 + U(-0.15,0.15)) + 峰时偏移 ±1h，`np.random.default_rng(seed)` 保证逐位确定性
- **DHW 总量守恒**：扰动只改小时分配形状，日总量不变（日耗热量 = `dhw_unit × persons` 决定）
- **质调节曲线无随机**：t_g(t_w) 由 6 参数确定性生成；柔性区间 = t_n±2°C 重算 + 分阶段流量 φ≥0.6 + 间歇小时数 n，是仿真/MPC 的可调空间
- **容错**：下游重建失败 fallback 类型级默认曲线 + 日志告警
- **rng 顺序变更属预期**（审阅补充）：新参数生成在 building_factory 插入新 rng 调用点 → 同 seed 下既有字段（U_wall 等）噪声值改变；golden 断言需更新，老城市 `--force` 重算（§6.4）

## 6. 下游接入

### 6.1 thermasim（仿真，全量接入）

- `composer_bridge.py` 补全新列映射（U_roof/SHGC/ACH 现有映射自动生效，替换默认值 0.5/0.5/0.5；**顺带修复 building_type/era/climate_zone 映射**，§4.1）
- BuildingCluster 2R1C：U_roof/SHGC/ACH/thermal_mass → 围护+热容（真实值）；internal_gains × occupancy_curve → 时变内热；tn_C + tn_range → 室温设定与约束；schedule_type+seed → occupancy/DHW 曲线；DHW 负荷并入热源侧供需
- **第一版接入范围**：occupancy/DHW/围护/热容优先；质调节供水温度边界为可选接入点
- **保持异构**：2R1C 的 envelope_area 标定不改（异构设计是 MPC 鲁棒性验证基础），只换 U 值

### 6.2 forge / scenario（预备，只装配不消费）

- **两条同步链**（审阅修正）：
  - gpkg 新列 ↔ `frontend/types/city.ts`（gpkg_writer → tile.py → pmtiles → BuildingProps）
  - `building_stats` ↔ `contracts/scenario.py` ScenarioModel 新增配置块 → `frontend/types/scenario.ts`（cross-stack contract 规则，Pydantic 模型变更必须同步 TS）
- forge 读 meta.json → ScenarioModel 增加 `building_stats` 配置块，LP 公式不动

### 6.3 前端（展示，最小化）

- 本期：侧边栏详情卡片显示新参数（末端类型、设计供回水温度、热容、DHW、现状/规划）
- **地图着色拆二期**（审阅建议）：tile.py 的 GeoJSON 导出无属性过滤，26 列会全量进 pmtiles 影响体积与加载；二期再做属性白名单或详情走 API

### 6.4 老城市数据

已 compose 城市推荐 `--force` 重新 compose（逐栋噪声依赖 rng 状态，回填无法保证种子一致；rng 顺序变更也要求重算）；不新增回填脚本。

## 7. 测试策略

1. **composer 单元测试**：范围校验（U_roof∈[0.1,2.0]、SHGC∈[0.1,0.9]、ACH∈[0.1,3.0]、tn∈[16,24]、occupancy∈[0,1]、persons≥1）；seed 确定性（同 seed 逐位相同）；DHW 总量守恒；联动映射（schedule_type↔类型含 school 细分、era↔节能等级↔qf 分类型）；质调节锚点（t_w=t_w' 时 t_g=设计值）；golden 断言随 rng 顺序变更更新
2. **validation.py 扩展**：新参数范围校验
3. **thermasim 集成测试**：小型 fixture → warm-up 平衡室温 ∈ tn±range；occupancy 后负荷曲线夜间低/白天高；DHW 日耗热量公式核对；**类型修复后 2R1C 的 wwr/内热按真实类型取值**
4. **物理对标**：zone 级设计热负荷密度 vs 附录 6-1 **分类型**面积热指标 ±15%；供暖年耗热量 vs §6.3 式 6-22
5. **回归**：pytest --cov-fail-under=80 + mypy --strict + ruff + tsc --noEmit；54 万栋 compose 耗时增量 ≤20%

## 8. 关键链路（固化进实现）

- **链路一（供水温度影响）**：末端类型 → 设计供回水温度 → K=a·Δt^b → 非设计工况实际散热量
- **链路二（质调节）**：6 参数（既有字段推导）→ t_g(t_w) 曲线 → 柔性区间（t_n 波动 + 流量档位 φ≥0.6 + 间歇小时数 n）

## 9. 参考（教材章节映射）

| 章节 | 内容 | 产出 |
|---|---|---|
| §1 | 设计热负荷、围护 K 值、附加修正、冷风渗透 | tn_C、U 值补全 |
| §2 | 末端装置、散热器幂律、地暖 | terminal_type、b、design_supply_return_C |
| §3 | 室内系统形式、单管逐层水温 | system_layout |
| §4-5 | 室内水力、蒸汽系统 | indoor_pressure_drop_kPa、design_flow、蒸汽预留 |
| §6 | 四类热负荷、DHW、年耗热量 | DHW 参数、qf 分类型表、building_stats |
| §7-8 | 热源、连接方式 | connection_type、热源可用性预留 |
| §9-10 | 管网水力、用户入口 | 承压/汽化约束（仿真输出侧） |
| §11-12 | 集中运行调节、初调节 | 质调节推导、柔性区间 |
| §13-15 | 蒸汽管网、敷设、应力 | 全部管网级（排除出逐栋） |
| §16-17 | 方案比选、自动化 | metering_and_thermostat、existing_or_planned、reliability 降级预留 |
