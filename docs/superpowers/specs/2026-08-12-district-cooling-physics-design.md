# 制冷楼宇物理 + 建筑级蓄冷（ThermaNexus 制冷全链）设计

> 2026-08-12 · 前置：spec 2026-08-10-mpc-cooling-window-design（C7 季节感知 + 168h 制冷段闭环窗口）、B3 制冷需求生成（2026-08-08）、`_cooling_gate` 溴化锂时段门控（0.1.41）
> 审查：subagent 审查（2026-08-12）修正 4 事实错误 + 5 遗漏——C13→C3 编号、intermittent 未接线、符号诊断改四端统一声明、SOC 回喂维度方案

## 1. 背景与问题

### 1.1 现状

- **LP 侧制冷机制已具备**：`cooling_hour_mask`（非供暖季 = 制冷段，日历口径）、溴化锂 `_cooling_gate` 时段门控（供热季零出力，`fuel_cost=0` 余热驱动简化）、C7 季节感知舒适带（制冷段 [cooling_setpoint_c ± Δ/2]，wuhan [24,28]）、B3 制冷需求生成（`max(−net_heat_demand, 0)/absorption_cop`，温度驱动——净热需求为负即制冷，**天然全年存在**）。
- **LP 域语义（本次设计的基础）**：制冷段 `demand[t,z]` = 网络侧热需求 = 冷负荷 ÷ `absorption_cop`（`demand.py`）；溴化锂 `x_out` 1:1 满足该需求（`_cooling_gate` 注："COP 已含需求侧折算"）；C2 热平衡与 MPC 1R1C 镜像（`_update_building_state`，`C·dT = Σx_out − demand − UA·(T_in−T_set)`）**自洽**——制冷段 chiller 正出力满足正需求，LP 侧无符号错误。
- **thermasim 无制冷物理（真实故障点）**：2R1C 楼宇只有散热器供热（`Q_supply = UA·max(0, T_supply−T_in)`，`building.py:216` 供热式注入）。闭环中溴化锂 setpoint 要么被丢弃（wuhan derived `sources.json` 无 chiller 源），要么被当供热注入 → 室内温度越出制冷带（实测 99.3% zone-step 违规）→ 中段 LP 不再 optimal → `closed_loop.py:128-131` RuntimeError（`mpc_cooling_verify.py` blocked）。
- **"不易调节热源"机制现状**：must_run 下限（O8 `chp_min_load`，`source_type=="must_run"`）✓ 已接线；`SitingConstraints.waste_heat_max_mw` 空间上限 ✓ 已接线（`_capacity.py:61-62`）；`intermittent` 字段 ✗ **未接线**（仅 `reuse.py:148` 消费，LP 容量约束不读）；wind 逐时上界按 `fuel_type=="wind"` 识别（`_base_model.py:_is_wind_source`）——**溴化锂余热逐时上界需新机制**（仿 wind 的 technology 识别模式）。
- **无蓄冷概念**：全项目无冷端存储（LP 无蓄冷技术、sim 无蓄冷模型）。

### 1.2 需求（2026-08-12 评审确认）

1. **制冷需求全年可能出现**——非仅夏季窗口；温度驱动（现状口径保持）。
2. **蓄冷是建筑级特性**——每栋大型公用建筑自带蓄冷装置（商场/数据中心/医院/大型写字楼）；每个蓄冷装置属于其建筑。与**蓄热（源侧站点级，现状 water_tank/pit_storage 等语义不变）明确区分**。
3. **工业余热白天多、不易规划侧调节**——溴化锂出力受逐时余热可用上限约束；蓄冷平抑余热与冷负荷的昼夜错配。

### 1.3 资格与容量量化评估（两城实际数据）

| 指标 | 武汉（545k 栋） | 西安（543k 栋） |
|---|---|---|
| 资格建筑数（≥10,000 m²，commercial/public/industrial） | 1,462 栋 | 1,945 栋 |
| 覆盖面积（占城市面积） | 50.3M m²（10.6%） | 48.9M m²（9.4%） |
| 估算蓄冷总容量（k=0.3 峰值日冷负荷 × 10h） | ~9 GWh | ~8.8 GWh |

- 阈值选择：5,000 m² 稀释"大型"语义（覆盖 60-85% 类型面积）；20,000 m² 使武汉 public 只剩 6 栋（医院几乎消失）——**10,000 m² 为默认甜点**（config 可配）。
- 数据中心：现行分类归入 industrial（内热 30 W/m² 全类型最高）→ 高冷负荷 → 蓄冷容量自动放大，无需专门分支。
- **资格口径对齐声明**：sim 逐栋资格集 `{commercial, public, industrial}`（composed 数据 per-building 分类，无 southern_commercial）；LP 侧制冷需求经 zone 聚合原型（commercial/southern_commercial 系——public/industrial 面积已并入 commercial 原型）覆盖，**无需改 `_COOLING_ARCHETYPES`**（plan 中加验证项：zone 聚合映射核对）。

## 2. 设计总览

```
composer（逐栋生成蓄冷属性 + zone 聚合）
  ↓ contracts: BuildingSpec +4 字段 / ModelInput +3 数组
LP 层（thermanexus）:
  溴化锂余热逐时上限（仿 wind 机制）+ cold_storage per-zone 蓄冷（C3 复用）
  + MPC SOC 初始条件注入 + 回喂
sim 层（thermasim）:
  楼宇制冷模型（负热注入，COP 转换）+ 每栋蓄冷 SOC 向量 + 引擎制冷接线
闭环验收: mpc_cooling_verify.py 168h 转绿（舒适违规 0 + 溴化锂 > 0 + 蓄冷充放可见）
```

## 3. 契约层（contracts）

### 3.1 `BuildingSpec` 新增字段（4 项，None 语义）

| 字段 | 类型 | 语义 |
|---|---|---|
| `cold_storage_capacity_MWh` | float \| None | 建筑蓄冷容量 [MWh 冷]；None = 无蓄冷（零容量） |
| `cold_storage_power_MW` | float \| None | 最大充/放冷功率 [MW] |
| `cold_storage_rte` | float \| None | 充放综合效率（round-trip）；None → 0.85 |
| `cold_storage_cop` | float \| None | 充冷电耗 COP（电驱扩展点预留；本期余热充能不用，None 默认） |

None 语义与现有 7 字段（tn_C 等）同惯例：缺列/无蓄冷建筑保持 None → 查表回退/零容量；**不得进 composer_bridge `_DEFAULTS`**。

### 3.2 composer 逐栋生成规则

- **资格判定**：`building_type ∈ {commercial, public, industrial}` 且 `floor_area_m2 ≥ cold_storage_area_threshold_m2`（config，默认 10,000）。
- **容量**：`capacity_MWh = k_storage × 峰值冷负荷_MW × 等效满负荷小时数`——峰值冷负荷 = 面积 × 冷负荷密度（commercial 60 / public 55 / industrial 70 W/m²，类型可覆盖）；等效满负荷小时数默认 10h（商业空调日等效满负荷 8-12h，config 可配）；`k_storage` 默认 0.3，building_type 可覆盖。**修正注记（2026-08-12 审查）**：原稿"峰值 × 24"与 §1.3 量化估算（×10h）差 2.4×——以等效满负荷小时数统一（物理依据：日等效满负荷非 24h）。
- **功率**：`power_MW = capacity_MWh / 充冷窗口 h`（默认 8h，config 可配）。
- **rte**：默认 0.85。
- 产出：BuildingSpec 字段 + `meta.json building_stats` zone 聚合（capacity/power 逐栋求和，供 LP 消费——延续 building_stats"优化层预备"惯例）。

### 3.3 `ModelInput` 新增数组（3 项）

| 字段 | shape | 语义 |
|---|---|---|
| `zone_cold_storage_MWh` | [Z] | zone 聚合蓄冷容量（composer meta → data pipeline） |
| `zone_cold_storage_power_MW` | [Z] | zone 聚合充放功率 |
| `waste_heat_factor` | [T] \| None | 溴化锂逐时余热可用因子 [0,1]；None = 无约束（向后兼容） |

- 蓄冷数组全 0 时约束静默跳过（不激活）——旧场景零影响。
- `waste_heat_factor` 数据来源：场景配置参数化生成（`optimization.waste_heat_day_factor` / `waste_heat_night_factor` / 切换小时，默认白天 1.0 / 夜间 0.2）→ `thermanexus.data` 构造 [T] 曲线。None（默认）= 现状免费无限语义。

## 4. LP 层（thermanexus）

### 4.1 溴化锂余热逐时上限（仿 wind 机制接入 capacity_limit 规则）

```
∀t, z:  x_out[absorption_chiller, z, t] ≤ waste_heat_factor[t] × x_cap[absorption_chiller, z]
```

- **实现位置（审查修正 2026-08-12）**：仿 wind 先例**分支写进 capacity_limit 规则，三处重建点**——① `_capacity.py` `_capacity_rule`（C1 工厂基础）；② `operation.py` `fix_capacities` `_operation_capacity_rule`（运行侧重建）；③ `investment.py` `add_investment_variables` `_invest_capacity_rule`（投资侧重建——`_capacity.py` 规则在两条生产路径均被删除重建，投资侧分支缺失则投资 LP 夜间余热免费无限）。**不建独立约束工厂**——独立工厂的规则在 `_build_base_model` 构建期捕获 `x_capacity` 对象，`fix_capacities`/`add_investment_variables` 删除重建 Param 后旧闭包引用失效/回到 1e9（wind 2026-08-07 审查 P1 缺陷先例：operation LP 与 MPC LP 高估风电出力）。三处必须同步维护（未来新增重建点需照加）。
- 激活条件：`waste_heat_factor` 注入且源集含 `absorption_chiller`——旧场景/调用方（None）零影响（与 `_cooling_gate` 同模式）。
- 技术识别：仿 wind 模式显式技术集（`absorption_chiller`），**不依赖 `intermittent` 字段**（该字段未接线）。
- 语义：余热 = 外生逐时上限，**无 must_run 下限**——余热是"有就免费利用"，不是"必须烧掉"。
- 与 `_cooling_gate` 正交：gate 管时段归零（供热季 0），本约束管制冷段内逐时上限。

### 4.2 蓄冷 = per-zone storage 技术 `"cold_storage"`（C3 复用）

蓄冷作为 storage 技术进入 LP，动力学复用 **C3 `storage_dynamics`**（`_storage.py`，日内 per-zone SOC 递推；C13 `seasonal_storage` 跨典型日语义不适用）：

```
SOC[z, t+1] = SOC[z, t] + x_charge[z, t] − x_discharge[z, t]        （RTE 折算入 x_charge）
0 ≤ SOC[z, t] ≤ zone_cold_storage_MWh[z]
0 ≤ x_charge[z, t], x_discharge[z, t] ≤ zone_cold_storage_power_MW[z]
```

- **功率上界覆盖**：C3 默认 `c_rate × cap` 路径对 `"cold_storage"` 技术由 `zone_cold_storage_power_MW[z]` 数组**直接覆盖**（约束工厂特判；容量同样由 zone 数组覆盖 catalog 值）。
- **单位语义**：蓄冷量（MWh 冷）与溴化锂出力同单位系——COP 已折叠进 `demand` 生成（`÷ absorption_cop`），C2 内所有制冷量一致（见 §4.3 四端声明）。
- **C2 热平衡接入**：现有 `x_discharge − x_charge` 项符号天然正确——充冷 = 制冷段需求额外项（余热富余时段溴化锂出力进蓄冷），放冷 = 补余热不足时段需求。
- **时段门控**：蓄冷只制冷段充放（`cooling_mask` 门控，仿 `_cooling_gate` 模式）——供热季蓄冷闲置（x_charge = x_discharge = 0）。
- **投资 LP**：蓄冷容量为**固定输入**（建筑属性），非投资变量——投资决策为溴化锂装机（蓄冷削峰 → 溴化锂容量减小），容量套利由投资 LP 自动权衡。蓄冷容量投资优化 = 扩展点（§8）。

### 4.3 符号与单位四端统一声明（审查修正版）

**MPC 镜像（`_update_building_state`）不改**——其与 C2 自洽（`C·dT = Σx_out − demand − UA·(T_in−T_set)`，制冷段 chiller 正出力满足正 demand，T_indoor 演化一致，符号正确）。原"MPC 符号必错"诊断不成立（审查确认）。

四端语义统一（plan 实现时逐端核对，测试断言）：

| 端 | 语义 |
|---|---|
| LP `demand` 生成 | 冷负荷 ÷ `absorption_cop`（现状，不变） |
| LP C2 / chiller `x_out` | 网络侧热需求 1:1 满足（现状，不变） |
| MPC `_update_building_state` | C2 镜像（现状，不变） |
| **sim 楼宇制冷** | **`Q_cool = setpoint × absorption_cop`**（新）——setpoint 为网络侧热出力，制冷量按 COP 还原；COP=1 场景（wuhan 现状 `absorption_cop: 1.0`）数值等价直供 |

sim 侧 COP 转换是**新增定义**（消除"欠冷 COP 倍"风险）；`absorption_cop` 从场景配置读取（`optimization.absorption_cop`，默认 1.0 向后兼容）。

### 4.4 MPC SOC 回喂与充放指令（审查修正版）

- **`MPCState` 新增 `cold_storage_soc: list[float]`**（每 zone 一个，MWh 冷）——不并入现有 `soc`（其为 storage_ids 平面列表、无 zone 维度，`closed_loop.py:94,176-191` 按 storage_ids zip）。
- **观测**：`Observation.storage_soc["cold_storage_{zone}"]` = zone 蓄冷 SOC **绝对值 [MWh 冷]**（与现有 LayeredStorage 的 [0,1] 分数语义区分——契约文档注明，`contracts/mpc.py:68` 注释需更新）。
- **回喂**：closed_loop 按 `"cold_storage_{zone}"` 键收集 → `MPCState.cold_storage_soc`；**`_step_lp` 新增 SOC 初始条件注入**（现仅 `t_indoor_init` + `fix_capacities`，`mpc.py:410-421`；operation.py `soc_init_pin` 模式复用）→ C3 递推初始条件。
- **充放指令下发**：蓄冷充放由**调度决定**（与 LP 一致，sim 不自治补缺口）。`ControlCommand.storage_commands["cold_storage_{zone}"]`（复用现有 charge (+)/discharge (−) 语义：充冷 + / 放冷 −，[MW]）。此即 `closed_loop.py:154 TODO(storage)` 的接线点（本期落地）。
- **兼容**：无蓄冷场景 storage_commands 空、MPCState.cold_storage_soc 空列表 → 现有行为逐字节等价。

## 5. sim 层（thermasim）

### 5.1 楼宇制冷模型（BuildingEnsemble 扩展）

- 制冷能力判定：`building_type ∈ {commercial, public, industrial}`（逐栋，§1.3 口径；住宅无——分体空调不在网）。
- 每栋建筑蓄冷 SOC 向量（N 栋，浮点数组 [MWh 冷]，与 2R1C 状态并行推进），`step()` 增加充放冷输入。
- **直供**：溴化锂 setpoint → `Q_cool = setpoint × absorption_cop`（§4.3 四端声明），作用于室内空气节点（负热注入）：`C_air·dT/dt = ... − Q_cool`。
- **充放由调度决定**（`storage_commands["cold_storage_{zone}"]`，§4.4）：放冷（−）负热注入 `C_air·dT/dt = ... − Q_discharge`；充冷（+）进蓄冷：`SOC += Q_charge·dt·rte`。zone 制冷 = 直供 + 放冷（LP 经济性自动分配：余热免费 → 白天直供优先，蓄冷补余热不足时段）。
- 物理约束：`0 ≤ SOC ≤ capacity`，`Q_charge/discharge ≤ power`（越界饱和，不抛异常——与引擎"不阻塞演示"惯例一致）。

### 5.2 引擎接线（SimulationEngine）

- 溴化锂源（technology == "absorption_chiller"）在引擎中改为**冷源**语义：setpoint MW → 制冷出力（×COP）→ 路由 zone 楼宇（直供），**不再进入供热供水温度路径**（与现有 HeatSourceModel 供热语义分叉——按 technology 分派）。
- 蓄冷充放指令经 `storage_commands["cold_storage_{zone}"]` 下发（§4.4）→ BuildingEnsemble 执行，SOC 状态跨步持久。
- 制冷响应由**调度驱动**（dispatch > 0 即制冷），不依赖日历季节——全年制冷需求由 MPC 调度自然表达。
- 回水温度：制冷段回水 = 楼宇放冷后的回水温度（显热 ΔT 语义），冷源侧 T_supply 为低温供水（7°C 级参数化）；**本期冷网水力不扩展**——制冷段管网沿用现有网络拓扑，冷量按 zone 路由（sim 冷端为"zone 直接制冷"模式，网络级冷输送 = 扩展点）。
- 观测：`zone_indoor_temps` 不变；zone 聚合蓄冷 SOC 进 `storage_soc`（键 `"cold_storage_{zone}"`，MWh 冷，§4.4）。

## 6. 闭环验收（mpc_cooling_verify.py 转绿）

168h 制冷段闭环（wuhan-001，window="cooling"，mode="lp"）三断言：

1. `comfort_viol == 0`（带内 [24,28]，C7 同式 config 派生）
2. `chiller_total > 0`（溴化锂被调度）
3. **蓄冷行为可见**（新增断言字段，落点由 plan 定义——现 `mpc_cooling_verify.py:182` 仅两断言）：富余时段（余热曲线高位而冷负荷低）SOC 上升、傍晚/夜间 SOC 下降、直供与放冷互补

## 7. 测试计划与数据依赖

### 测试

| 层 | 用例 |
|---|---|
| LP 单元 | 余热曲线约束（factor 上限生效/None 跳过）；蓄冷 C3（SOC 递推、zone 功率数组覆盖、RTE）；蓄冷时段门控（供热季闲置）；四端一致性（§4.3：demand÷COP ↔ sim×COP ↔ C2 ↔ 镜像） |
| sim 单元 | 蓄冷 SOC 推进（充放边界饱和）；直供负热注入（室温下降，COP 转换）；制冷路由（溴化锂 → 直供/充冷分派） |
| 闭环集成 | 48h LP：溴化锂 + 蓄冷联合调度（富余时段充/不足时段放）；168h 全闭环转绿 |
| 兼容 | 旧场景（无蓄冷数组/无 waste_heat_factor/无 chiller 源）回归逐字节等价 |

### 数据依赖与检查单（实现前置）

1. **wuhan-001 derived 需含溴化锂源**：现状 `sources.json` 无 absorption_chiller（且 scenario heat_source_sites 为空——数据陈旧）——需重生成场景/derived（forge 路径，含 cooling_demand 场景）。
2. **composer meta building_stats 增加蓄冷 zone 聚合**：需重跑 composer（或增量生成）→ `zone_cold_storage_*` 数组；**derived 重物化**（`_LP_UNIT_GUARD`，assemble.py:46-51 单位守卫）。
3. 两数组均为 0 时约束不激活——重跑前旧场景仍可跑（兼容）。
4. **版本 bump 四文件**：pyproject.toml / uv.lock / frontend/package.json / package-lock.json（0.1.45 → 0.1.46）。
5. **zone 聚合映射验证**（§1.3）：public/industrial 面积并入 commercial 原型——LP 制冷需求覆盖确认。

## 8. 分期与扩展点

**本期**：§3-§7 全链（契约 + LP + sim + 闭环验收 + 测试 + 数据重生成）。

**扩展点（spec 注记，不本期实现）**：
1. 蓄冷容量投资优化（LP 决策变量 + capex 进 techno-economic，现实冰蓄冷 ~10-30 万元/MWh）
2. 电驱谷电充能（`cold_storage_cop` 字段已预留——充电耗电 = x_charge/COP × 实时电价进目标函数）
3. `industrial_waste_heat` 显式技术接入（装机 + `waste_heat_max_mw` + 逐时曲线 + must_run/intermittent 组合语义；`intermittent` 字段如需 LP 消费需另行接线）
4. 冷网水力/管网级冷输送（sim 网络层扩展）

## 9. 关键决策记录

| 决策 | 选择 | 理由 |
|---|---|---|
| 蓄冷归属 | 建筑级（BuildingSpec 属性，逐栋生成、zone 聚合） | 现实：蓄冷装置属于具体建筑（商场/医院/数据中心）；与蓄热（源侧站点级）区分；用户明确 |
| 蓄冷充能 | 溴化锂余热（C2 符号天然正确） | 余热免费驱动简化与现状一致；谷电电驱为扩展点（`cold_storage_cop` 预留） |
| 余热语义 | 逐时可用上限（仿 wind `fuel_type` 识别模式，显式技术集） | 余热白天多、不易规划调节 = 外生逐时天花板；无 must_run 下限；`intermittent` 字段未接线不依赖 |
| 蓄冷 LP 形态 | per-zone storage 技术复用 **C3**，容量/功率由 zone 聚合数组直接覆盖 | 与现有 storage 动力学同构；容量固定输入（建筑属性）；C13 为跨典型日语义不适用 |
| 符号方案 | 四端统一声明：MPC 镜像不改（与 C2 自洽）；sim 制冷量 = setpoint × absorption_cop | 审查纠正"MPC 符号必错"误诊——真实故障在 sim 供热式注入 + derived 缺 chiller 源 |
| SOC 回喂 | `MPCState.cold_storage_soc`（per zone，MWh）独立于现有 `soc` 平面列表；`_step_lp` 新增初始条件注入 | 现有 soc 无 zone 维度（storage_ids zip）；观测键 `storage_soc["cold_storage_{zone}"]` |
| 蓄冷时段门控 | cooling_mask 门控（供热季闲置） | 与溴化锂 `_cooling_gate` 同模式，旧场景零影响 |
| 资格阈值 | 10,000 m² 默认（config 可配）；sim 资格集 {commercial, public, industrial}，LP 侧经 zone 聚合覆盖 | 两城数据：5k 稀释、20k 武汉 public 仅 6 栋；10k 覆盖 ~10% 城市面积；不改 `_COOLING_ARCHETYPES` |
| 冷网水力 | 本期不扩展（zone 直接制冷模式） | 网络级冷输送 = 扩展点；168h 验收不依赖管网级冷物理 |
