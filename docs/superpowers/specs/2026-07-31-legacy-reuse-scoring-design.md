# 利旧匹配完整评分法 + 换热站/二级网建模——整体设计

> Generated: 2026-07-31
> Status: Draft
> Related: `ref/literature/gap-literature/04-legacy-retrofit.md`、`16-substation.md`、`ref/lecture/从规模扩张到系统重构-胡景童.md`

## Context

利旧匹配（#4）是胡景童提出的三大规划问题之一，也是中国供热转型的独特挑战——10.6 万公里既有管网的资产利用。竞赛差异化包已实现温度匹配（C16 容量折减）与管网容量（C17 上限）两条硬约束，但三个维度仍未覆盖：空间（新热源距负荷中心的管网扩展成本）、时间（既有 CHP 出力特性 vs 新热源间歇性的缓冲）、以及改造经济性/利旧评分完全缺失。换热站（#16）与二级管网作为存量资产的大头，纳入本设计实现范围。

**核心原则：利旧是结果不是目标。** LP 只做经济性嵌入（扩展 CAPEX 计入目标），利旧行为由经济最优自然涌现；评分层测量 + 归因。不设强制利旧率约束——强制 θ 是"指标导向"，完整经济核算下自然达到的利旧率才是"价值导向"。

## Architecture

```
┌───────────────────────────────────────────────────────────────┐
│ 分析层 reuse.py（纯函数）                                      │
│   compute_reuse_report(scenario, lp_result) → ReuseReport       │
│   四维分项（空间/时间/温度/经济）+ 资产类别 × 加权综合          │
├───────────────────────────────────────────────────────────────┤
│ 优化层（纯 LP，零离散变量）                                     │
│   objectives.py:      + 网络扩展 CAPEX 成本项（线性，仅 cost 目标）│
│   constraints/_substation.py (C18): 换热站容量 + 热损（线性）    │
│                       注册到 INVESTMENT + OPERATION 双列表       │
│   constraints/_thermal_balance.py: 换热站热损接入 zone 流入      │
├───────────────────────────────────────────────────────────────┤
│ 集成层                                                        │
│   route_compare.py: 两阶段求解（投资定容→运行调度）+ 第三轴     │
│   scripts/experiments/reuse_greenfield.py: 离线绿色基线对比     │
├───────────────────────────────────────────────────────────────┤
│ 合约层（scenario JSON 扩展，全部可选、向后兼容）               │
│   SubstationDef / SourceParams.distance_to_network_m           │
│   LegacyNetworkConfig 扩展 / ScenarioModel.reuse_scoring       │
└───────────────────────────────────────────────────────────────┘
```

**方案级决策（更换/保留/升级）不进 LP**——管段与换热站的更换是离散决策（MILP），优化核心保持纯 LP。方案级对比在分析层以场景变体完成，符合分层递阶"规划层定方案、运行层定调度"的思想。

## Module Interfaces

### 合约层（contracts/scenario.py）

```python
class SubstationDef(BaseModel):
    """换热站资产定义——利旧评分与 C18 约束的数据源"""
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: str
    zone_id: str
    capacity_MW: float                # 换热站额定容量 [MW]
    is_existing: bool = False
    replacement_value_CNY: float = 0.0  # 置换价值——利旧评分 + 绿色基线
    heat_loss_pct: float = 0.03       # 换热站热损 2-5%
    delta_T_ratio: float = 1.0        # 大温差升级系数（升级后 1.3-1.5）

class ReuseScoringConfig(BaseModel):
    """利旧评分权重配置——默认等权 0.25（归一化 Σw = 1）"""
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    spatial_weight: float | None = None    # None → 按置换价值加权
    temporal_weight: float | None = None
    temperature_weight: float | None = None
    economic_weight: float | None = None
```

扩展字段：
- `SourceParams` + `distance_to_network_m: float = 0.0`（与既有管网接入距离，0 = 本地无需扩展）；+ `intermittent: bool = False`（天气约束源标记——时间匹配度识别用；太阳能/风电/工业余热按可用性限出力时置 True；`source_type == "must_run"` 不依赖此字段）
- `LegacyNetworkConfig` + `pipe_unit_cost_CNY_per_MW_m: float | None = None`（扩展成本单价；None = 不激活）
- `NetworkConfig`（C4 一次网，`PipeDef.is_existing` 所在）+ `pipe_replacement_cost_CNY_per_m: float | None = None`（绿色基线重建管段造价）；+ `pipe_lifetime_years: int = 30`（扩展 CAPEX 年化寿命）
- `ScenarioModel` + `substations: list[SubstationDef] = []`；+ `reuse_scoring: ReuseScoringConfig = ReuseScoringConfig()`

### 优化层

```python
# constraints/_substation.py — C18，激活条件：model._substation_capacity 非空
# 注册到 INVESTMENT_CONSTRAINTS + OPERATION_CONSTRAINTS 双列表
# （与 C4 network、C8 tree 一致——换热站是基础设施物理约束，两个 LP 都需要）
@register("substation")
def add_substation_constraints(model, config, model_input) -> None:
    """换热站容量 + 热损约束。

    容量（C18a）：zone z 的一次侧到达受限（用 x_transfer_delivered，
    与 C2 流入项同一变量，保证物理一致）——
        sum(x_transfer_delivered[t, src, z] for (src,z) in P) ≤ _substation_capacity[z]
    其中 _substation_capacity = Param[Z]（按 zone 聚合，
    与 _legacy_capacity 模式一致）= Σ_s capacity_s × delta_T_ratio

    大温差升级（delta_T_ratio > 1）不改变 LP 结构——
    系数配置化，升级 vs 保留由场景变体对比决策。

    热损（C18b）实现在 _thermal_balance.py 内（门控修改，与 C2 现有
    hasattr 门控风格一致）：当模型含 ``_substation_loss`` Param 时，
    zone 流入项就地折减为 x_transfer_delivered × (1 − loss)——不得
    覆盖 x_transfer_delivered 原值（C4 依赖其定义）。
    管损（C4）与换热站热损是两层物理效应，分别建模。
    """
```

- `objectives.py` 投资 LP CAPEX 部分增加（**仅 cost 目标**；emission 目标不含任何成本项，扩展成本同样不含）：
  ```
  extension_capex = Σ_i Σ_z x_new[i,z] × distance_to_network_m[i] × pipe_unit_cost_CNY_per_MW_m
  ```
  年化使用 `pipe_lifetime_years`（默认 30，管道与热源寿命不同）的 CRF；`pipe_unit_cost_CNY_per_MW_m = None` 时该项为零。

### 分析层（analysis/reuse.py）

```python
@dataclass
class ReuseReport:
    scores: dict[str, float]          # spatial / temporal / temperature / economic
    composite: float                  # Σ w_d × s_d
    asset_reuse: dict[str, float]     # 资产类别 → 利旧率（source / primary_pipe / secondary_pipe / substation）
    delta_T_upscale_MW: float         # 大温差升级带来的输送能力提升量

def compute_reuse_report(scenario: Config, lp_result: SolveResult) -> ReuseReport:
    """四维利旧评分——纯函数，零 Pyomo 模型引用。"""
```

#### 四维评分定义

| 维度 | 定义 | 数据来源 | 边界行为 |
|------|------|----------|----------|
| 空间匹配度 | `1 − 扩展CAPEX / 新源总CAPEX` | 容量计划（投资 LP `x_new` 或路线配置）+ `distance_to_network_m` + 单位管价 | 无新源 → 1 |
| 时间匹配度 | `1 − σ(净负荷)/σ(不可调度供给)`；净负荷[t] = Σ_z 需求[t,z] − Σ_z Σ_{i∈N} x_out[t,i,z] − Σ_z Σ_s (x_discharge − x_charge)[t,s,z]（储热净放电，放电为正——储热缓冲间歇性）；N = `source_type == "must_run"` ∪ `intermittent == True`；σ 为跨 zone 求和后的时间维度标准差，按求解 horizon 计算（典型日或全季随评分输入而定）；分母 σ < 1e-9 → 1 | LP 解 `x_out` + 储热调度 + 需求曲线 | 空集 → 1（无历史约束天然匹配） |
| 温度匹配度 | `Σ min(1, T_maxⁱ/supply_T)·x_outⁱ / Σ x_outⁱ` | LP 解 `x_out` + `source_t_max` + `supply_temp_C` | 全高分源 → 1 |
| 经济利旧率 | `保留资产置换价值 / (保留 + 新建)资产置换价值` | 容量计划 + 配置数据（置换价值） | 纯新建 → 0 |

**统一输入约定（H3 裁决）**：reuse 评分取 **cost 最优解的容量计划 + 其调度**（经济一致性——评分度量经济理性）。emission 求解仅提供排放坐标，不用于评分。

综合分 = Σ w_d × s_d；**默认等权 0.25**（归一化 Σw = 1），`reuse_scoring` 显式设置时按相对比例归一化（未设置维度按默认 0.25 参与）。

#### 资产类别注册表

| 类别 | 数据 | 评分 | 角色 |
|------|------|------|------|
| 热源 | `spatial.zones[*].existing_sources`（每 zone 的 source_id → MW；置换价值 = 容量 × `capex_CNY_per_kW`） | 保留源置换价值/总置换价值 | 判别维度 |
| 一次管网 | `LegacyNetworkConfig.pipes` | 保留管段置换价值/总置换价值 | 判别维度 |
| 二级管网 | C8 已建模；`PipeDef.is_existing` 在 physics 构造器中被硬编码 False（distribution.py），**利旧数据须取自场景配置而非 physics 模型** | 保留管段置换价值/总置换价值 | 报告展示（给定场景为常量——LP 不决策二次网更换） |
| 换热站 | `SubstationDef.is_existing` | 保留站置换价值/总置换价值 | 判别维度（C18 使保留站真实影响调度） |

### 集成层

**route_compare 两阶段升级（H2 裁决）**：每条路线按项目既有的两阶段分解求解——
1. **投资 LP**（典型日，cost 目标）定容量：`x_new` 由路线约束集决定（如 distributed 路线无 network/tree 约束，管网源自然受限）——容量计划是路线差异的实质
2. **运行 LP**（固定容量，emission 目标）求调度 → 排放坐标
3. 每路线输出 `(total_annualized_cost, emission, reuse_score)` 三元组；成本轴升级为**年化总成本（含 CAPEX）**——更正确的规划指标

`RouteResult` + `reuse_score`（综合分）+ `reuse_breakdown`（四维）；对比输出扩展为成本–排放–利旧度，三路线非支配定义升级到三维。**三维支配条件（M2 裁决，利旧度最大化）**：A 支配 B ⟺ cost_A ≤ cost_B ∧ emission_A ≤ emission_B ∧ reuse_A ≥ reuse_B，且至少一个严格不等。

三路线对应"替代/整合/新建"三类城市场景，利旧度使对比具备量化语境。

**绿色基线离线工具**（`scripts/experiments/reuse_greenfield.py`，不进演示路径）：
- 克隆场景 → 改写规则（H4 裁决）：
  - 热源：`is_existing` 源改写为 `new`，CAPEX 用现有 `capex_CNY_per_kW`（无需新字段）
  - 管网：全部管段按 `pipe_replacement_cost_CNY_per_m` 重建（网络从零建，无扩展项——扩展 CAPEX 语义仅存在于实际方案）
  - 换热站：全部按 `replacement_value_CNY` 计费
  - 管网/换热站重建成本按 CRF 年化（`pipe_lifetime_years` / 20 年），与 LP 目标口径一致
- 输出：`利旧经济收益 = cost(greenfield) − cost(实际方案)`；四维评分对比
- 用途：实验报告、论文、答辩材料——"改造比全部新建省 X 亿元"

## 数据与假设

| 数据 | 来源 | 备注 |
|------|------|------|
| `distance_to_network_m` | scenario JSON 配置（**按源索引**——同一技术的多厂址无法区分，属已知局限，见 M5） | 竞赛演示用西安真实数据；远端地热田 40-50 km 级 |
| `pipe_unit_cost_CNY_per_MW_m` | 造价文件/文献 | 参考：一次网 ~2,000-4,000 CNY/MW·m（随管径） |
| `pipe_lifetime_years` | 场景配置 | 默认 30（管道与热源寿命不同），扩展 CAPEX 年化用 |
| `pipe_replacement_cost_CNY_per_m` | 造价文件 | 一次网置换 ~10,000-30,000 CNY/m |
| `replacement_value_CNY` | 场景配置 | 换热站置换 ~200-500 万 CNY/座（随容量） |
| `heat_loss_pct` | 文献（2-5%） | 换热站热损默认 3% |
| `delta_T_ratio` | 大温差机组文献 | 太原案例：升级后输送能力 +30-50% |

## 测试计划

| 测试 | 验证 |
|------|------|
| `tests/test_analysis/test_reuse.py` | 四维评分手算值；边界（空不可调度集 → 1、无新源 → 1、纯新建 → 0）；权重（全 None → 等权 0.25；部分设置 → 覆盖后归一化 Σw=1）；评分输入约定（取 cost 解） |
| `tests/test_constraints/test_substation.py` | C18 在 INVESTMENT + OPERATION 两列表均激活后 hasattr；容量上界手算（用 x_transfer_delivered）；热损系数折减手算（不覆盖原变量） |
| `tests/test_objectives.py` 扩展 | 扩展 CAPEX 项手算（含 None 不激活分支、pipe_lifetime_years 年化、emission 目标不含该成本项） |
| `tests/test_analysis/test_route_compare.py` 扩展 | 两阶段求解流程（投资定容 → 运行调度）；第三轴字段；三维非支配（含利旧度最大化方向） |
| `tests/test_scripts/test_reuse_greenfield.py` | 小场景基线对比数字校验（热源/管网/换热站三条改写规则各一例） |

## Scope（范围外）

- #17 末端类型建模（二次网供温作为场景配置而非决策）
- 换热站级 MPC 调度（Hermansen 2022 路线，属运行层，与后续 MPC 工作合并）
- 管段/换热站更换的 LP 内离散决策（保持纯 LP，走场景变体）
- 动态演示中的绿色基线对比（离线工具专用）
- 利旧率强制约束（θ）——已明确取消

## Competition Narrative

1. **空间**："远端地热田接入既有管网需要扩展 40 km，扩展成本计入目标后，优化器自动权衡远源 vs 本地热泵"——第一次让空间决策有经济基础
2. **时间**："净负荷波动率量化缓冲效果——既有 CHP 的刚性出力与新热源的间歇性被储热吸收到何种程度"
3. **温度**："低温热源接入 110°C 管网自动折减，折减损失成为温度匹配度的直接度量"
4. **利旧经济性**："我们不强制利旧，完整经济核算下利旧率自然达到 X%，比全部新建省 Y 亿元"——绿色基线离线对比提供数字
5. **换热站**："大温差吸收式换热机组——管径不变、输送能力 +30-50%，太原 50+ 站案例"——不换管道提升输送能力，利旧叙事的核心亮点
6. **三路线**：成本–排放–利旧度三维对比，量化"替代/整合/新建"三类场景的资产利用差异
