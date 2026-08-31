# 竞赛差异化增强包——整体设计

> Generated: 2026-07-30
> Status: Draft
> Related: `ref/lecture/从规模扩张到系统重构-胡景童.md`

## Context

胡景童老师的演讲《从规模扩张到系统重构》指出了中国供热行业转型的核心方向。ThermaNexus 已修复了 7 个缺口（quick-win 5 + 温度梯级利用 + GasCHP），剩余 5 个缺口需要整体规划、分层实现，形成竞赛差异化竞争力。

**设计原则**：
- 匹配现有 thermanexus 分层架构（physics → optimization → analysis → api）
- 每个模块独立可测、可增量添加
- 竞赛展示时有清晰技术叙事

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  Presentation Layer (API + Frontend)                        │
├─────────────────────────────────────────────────────────────┤
│  Analysis Layer (纯函数：result + scenario → report)         │
│  revenue.py / diagnostics.py / route_compare.py            │
├─────────────────────────────────────────────────────────────┤
│  Optimization Layer (约束工厂)                               │
│  _city_mode.py / _legacy_temp.py / _legacy_network.py      │
├─────────────────────────────────────────────────────────────┤
│  Scenario Layer (Config 扩展)                                │
│  CityType / LegacyNetworkConfig / PricingModel             │
└─────────────────────────────────────────────────────────────┘
```

## File Organization

### 新建文件 (16)

| 层 | 文件 | 职责 |
|----|------|------|
| Optimization | `thermanexus/optimization/constraints/_city_mode.py` | 城市场景约束 |
| Optimization | `thermanexus/optimization/constraints/_legacy_temp.py` | 温度匹配约束 |
| Optimization | `thermanexus/optimization/constraints/_legacy_network.py` | 管网输送约束 |
| Analysis | `thermanexus/analysis/revenue.py` | 收入/利润分析 |
| Analysis | `thermanexus/analysis/diagnostics.py` | 能效诊断 |
| Analysis | `thermanexus/analysis/route_compare.py` | 三路线对比 |
| API | `thermanexus/api/routes/compare.py` | /api/compare |
| API | `thermanexus/api/routes/diagnostics.py` | /api/diagnostics |
| Test | `tests/test_constraints/test_city_mode.py` | 城市场景测试 |
| Test | `tests/test_constraints/test_legacy_temp.py` | 温度匹配测试 |
| Test | `tests/test_constraints/test_legacy_network.py` | 管网约束测试 |
| Test | `tests/test_analysis/test_revenue.py` | 收入分析测试 |
| Test | `tests/test_analysis/test_diagnostics.py` | 诊断测试 |
| Test | `tests/test_analysis/test_route_compare.py` | 路线对比测试 |
| Test | `tests/test_api/test_compare.py` | compare API 测试 |
| Test | `tests/test_api/test_diagnostics.py` | diagnostics API 测试 |

### 修改文件 (5)

| 文件 | 改动 |
|------|------|
| `contracts/scenario.py` | +CityType, +LegacyNetworkConfig, +PricingModel；扩展已有 ScenarioModel |
| `contracts/model_input.py` | +existing_pipe_capacity 可选数组 |
| `thermanexus/optimization/_base_model.py` | 注入 legacy network + pricing Param |
| `thermanexus/api/schemas.py` | +CompareResponse, +DiagnosticsResponse |
| `thermanexus/api/main.py` | 注册 compare + diagnostics 路由 |

## Module Interfaces

### Scenario Layer

```python
# contracts/scenario.py — 新增模型

from enum import Enum

class CityType(str, Enum):
    """城市场景分类——胡景童演讲三类场景"""
    NORTHERN_LARGE = "northern_large"    # 北方大城市：替代（保留管网，替换热源）
    NORTHERN_SMALL = "northern_small"    # 北方小县城：整合（小锅炉→区域供热）
    SOUTHERN_NEW = "southern_new"        # 南方新兴城市：新建（高起点规划）

class LegacyPipeDef(BaseModel):
    """既有管段定义——利旧匹配"""
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    from_zone: str
    to_zone: str
    length_m: float
    diameter_mm: float
    max_capacity_MW: float               # 管段剩余输送能力 [MW]

class LegacyNetworkConfig(BaseModel):
    """存量管网描述——用于利旧匹配约束"""
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    pipes: list[LegacyPipeDef]
    max_heat_transfer_MW: float          # 管网最大输送能力 [MW]
    supply_temp_C: float                 # 管网供水温度 [°C]
    is_looped: bool = False              # 环状/枝状

class PricingModel(BaseModel):
    """热定价模型——用于按需服务分析"""
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    mode: Literal["area", "heat", "two_part"]
    area_CNY_per_m2_year: float = 25.0           # 按面积：CNY/m²/年
    heat_CNY_per_MWh: float = 0.0                # 按热量：CNY/MWh
    basic_charge_CNY_per_m2_year: float = 0.0    # 两部制基本费
    metered_charge_CNY_per_MWh: float = 0.0      # 两部制计量费

# contracts/scenario.py — 扩展已有 ScenarioModel
class ScenarioModel(BaseModel):
    # ... 已有字段 ...
    # 新增字段：
    city_type: CityType = CityType.NORTHERN_LARGE
    legacy_network: LegacyNetworkConfig | None = None
    pricing: PricingModel = PricingModel(mode="area", area_CNY_per_m2_year=25.0)
```

### Optimization Layer

```python
# constraints/_city_mode.py
@register("city_mode")
def add_city_mode_constraints(model, config, model_input) -> None:
    """城市场景约束——根据 city_type 限制可用热源。
    
    - northern_large: must_run CHP 保留，分布式热源容量占比 ≤30%
    - northern_small: 无 must_run CHP，热泵优先（容量占比 ≥50%）
    - southern_new: 无 legacy，全类型可用，允许低温网

    Note: Must be registered in BOTH ``INVESTMENT_CONSTRAINTS`` and
    ``OPERATION_CONSTRAINTS`` — city_type affects both capacity planning
    and operational dispatch.
    """

# constraints/_legacy_temp.py
# 激活条件：hasattr(model, "source_t_max") 且 legacy_network 非空
@register("legacy_temp")
def add_legacy_temperature_constraints(model, config, model_input) -> None:
    """温度匹配约束——低温热源接入高温管网时容量折减。

    当 source_t_max[i] < legacy_network.supply_temp_C 时，
    该热源可用容量按温度比例折减：

        x_out[t, i, z] ≤ cap[i, z] × (source_t_max / network_supply_temp)

    无新变量——仅一条容量上界约束。
    折减后的 x_out 直接参与 thermal_balance (C2)，含义不变。
    """

# constraints/_legacy_network.py
# 激活条件：hasattr(model, "_legacy_network") 且既存热源容量已知
@register("legacy_network")
def add_legacy_network_constraints(model, config, model_input) -> None:
    """管网输送能力约束——新热源出力受限于既有管网剩余容量。

    sum(x_out[t, i, z] for i in new_sources) ≤ remaining_capacity[z]

    remaining_capacity[z] 来自 legacy_network.max_heat_transfer_MW，通过
    Param 注入模型（求解前已知），与投资 LP 中 x_capacity 的关系：
    - 投资 LP：x_new[i,z] ≤ remaining_capacity[z] ——限制新容量
    - 运行 LP：sum(x_out[t,i,z]) ≤ remaining_capacity[z] ——限制新出力

    注意：既存热源出力 = sum(config.spatial.zones[z].existing_sources.values())，
    是固定值（场景 JSON 配置），不从 LP 变量读取——避免循环依赖。
    """
```

### Analysis Layer

```python
# analysis/revenue.py
from thermanexus.optimization.solver import SolveResult

@dataclass
class ProfitReport:
    total_revenue_CNY: float
    total_cost_CNY: float
    profit_CNY: float
    revenue_by_type: dict[str, float]  # {"area": ..., "heat": ..., "basic": ..., "metered": ...}

def compute_profit_report(
    solve_result: SolveResult,
    scenario: Config,
    pricing: PricingModel,
) -> ProfitReport:
    """计算收入/利润——纯函数，零 Pyomo。

    数据路径：
    - solve_result.objective → 总成本（前提：LP 以 cost objective 求解）
    - sum(z.building_archetypes[].total_floor_area_m2 for z in ...) → 总面积
    - LP 总输出热量从 model_input 提取（非 SolveResult 自带）

    注意：SolveResult 字段名为 ``objective``，非 ``total_cost``。
    如以 emission objective 求解，则 objective 反映碳排放成本，
    收入分析需要重新求解 cost objective。
    """

# analysis/diagnostics.py
from thermanexus.optimization.solver import SolveResult

@dataclass
class Anomaly:
    device_type: str                     # "source" / "storage" / "pipe"
    device_id: str
    anomaly_type: str                    # "under_utilized" / "over_utilized"
    description: str
    severity: float

@dataclass
class DiagnosticReport:
    source_utilization: dict[str, float]   # source_id → 利用率 [0,1]
    anomalies: list[Anomaly]

def diagnose_dispatch(
    solve_result: SolveResult,
    model: ConcreteModel,               # 需已求解的 Pyomo model 读变量值
    config: Config,
) -> DiagnosticReport:
    """能效诊断——热源利用率 + 异常检测。

    纯函数——从已求解的 model 读取 x_out, x_capacity 变量值，
    对比额定容量计算利用率。

    不依赖 slack_report：slack_report 仅在 LP infeasible 时有值，
    optimal 解时为空。约束违反诊断改用对比 constraint body 与边界，
    但需要 solver 层暴露约束表达式——当前不实现，留为未来扩展。

    不报告 network_efficiency：管网热损隐含在 x_transfer 变量中，
    需对比 x_out 总和与 x_transfer 总和，当前不实现。
    """

# analysis/route_compare.py
from thermanexus.optimization.solver import SolveResult

_ROUTE_CONSTRAINTS: dict[str, list[str]] = {
    # 不同路线激活不同的约束集——比较不同技术方案的差异
    "large_network": [
        "capacity", "thermal_balance", "storage_dynamics",
        "network", "ramp", "supply_temp", "comfort", "tree",
        "siting", "electric_balance", "high_grade",
        "city_mode", "legacy_temp", "legacy_network",
    ],
    "district": [
        "capacity", "thermal_balance", "storage_dynamics",
        "network", "ramp", "supply_temp", "comfort",
        "siting", "electric_balance",
        # 无 tree（枝状二次网在小区域不显著）
        # 无 high_grade（小县城无 TCES）
        "city_mode",
    ],
    "distributed": [
        "capacity", "thermal_balance",
        "ramp", "supply_temp", "comfort",
        "siting", "electric_balance",
        # 无 network（户级热泵，无区域管网）
        # 无 tree（无二次网）
        # 无 storage_dynamics（户级储热体量小）
    ],
}

@dataclass
class RouteResult:
    route_type: str                      # "large_network" / "district" / "distributed"
    status: str                          # "optimal" / "infeasible" / "error"
    total_cost_CNY: float
    total_emission_tCO2: float
    solve_time_s: float
    # 不嵌入完整 SolveResult，只保留摘要

@dataclass
class RouteComparisonReport:
    routes: list[RouteResult]
    pareto_front: list[RouteResult]       # 非支配解集

def compare_routes(
    scenario: Config,
    routes: list[str] | None = None,
) -> RouteComparisonReport:
    """三路线对比——多次调用 LP，汇总 Pareto。

    routes: ["large_network", "district", "distributed"]
    每条路线使用不同的约束激活集（见 _ROUTE_CONSTRAINTS），
    分别以 cost 和 emission 目标求解，记录成本-排放坐标。

    注意：HiGHS 是 CPU-bound 进程内求解，asyncio.gather 不提供并行加速。
    如需并行（3x 加速），使用 ProcessPoolExecutor 多进程求解
    （不在当前实现范围内）。
    """
```

### API Layer

```
POST /api/compare
  Request:  { scenario_id: string }
  Response: {
    routes: [{ route_type, status, total_cost_CNY, total_emission_tCO2, solve_time_s }],
    pareto_front: [{ route_type, total_cost_CNY, total_emission_tCO2 }]
  }

POST /api/diagnostics
  Request:  { scenario_id: string }
  Response: {
    constraint_violations: [{ constraint_name, timestep, zone, severity }],
    source_utilization: { source_id: utilization },
    network_efficiency: float,
    anomalies: [{ device_type, device_id, anomaly_type, description, severity }]
  }
```

## Implementation Order

```
Step 1: Scenario Layer — CityType + PricingModel + LegacyNetworkConfig
        (~50 行, 0.5h)
        修改: contracts/scenario.py
        ↓
Step 2: Optimization Layer — _city_mode.py
        (~80 行, 1h)
        修改: constraints/__init__.py (注册到 OPERATION_CONSTRAINTS)
        ↓
Step 3: Optimization Layer — _legacy_temp.py
        (~60 行, 1h)
        修改: constraints/__init__.py, _base_model.py (注入 _legacy_network Param)
        ↓
Step 4: Optimization Layer — _legacy_network.py
        (~100 行, 1.5h)
        修改: constraints/__init__.py
        ↓
Step 5: Analysis Layer — revenue.py
        (~80 行, 1h)
        纯函数，不修改其他模块
        ↓
Step 6: Analysis Layer — diagnostics.py
        (~120 行, 1.5h)
        纯函数，不修改其他模块
        ↓
Step 7: Analysis Layer — route_compare.py
        (~150 行, 2h)
        调用 optimization 层，需 Step 2-4 完成
        ↓
Step 8: API Layer — compare.py + diagnostics.py + schemas
        (~200 行, 2h)
        修改: schemas.py, main.py
        ↓
Step 9: 全量测试 + 集成验证
        (~2h)
```

**总计**: ~840 行 + 测试，约 12-14 小时

## Data Sources & Assumptions

| 数据 | 来源 | 备注 |
|------|------|------|
| `legacy_network` 管网拓扑 | scenario JSON 手动配置或 composer 输出 | 竞赛演示用西安真实数据 |
| `legacy_network.supply_temp_C` | 管网设计参数 | 高温网 110°C，低温网 65°C |
| `pricing.heat_CNY_per_MWh` | 政府定价文件 | 参考值：50-80 CNY/MWh |
| `pricing.area_CNY_per_m2_year` | 供热协会统计 | 参考值：20-30 CNY/m²/年 |
| 三路线 LP 配置差异 | 约束工厂激活组合 | 见 `_city_mode.py` docstring |

## Verification

### Contract Tests
- 每个约束工厂：激活后 `hasattr(model, constraint_name)`
- 每个分析模块：固定输入 → 输出匹配手算值
- 每个 API：mock LP → 响应 schema 正确

### Integration Test
- 西安场景 + `city_type=northern_large` → 完整 LP → compare API → 3 路线结果
- 西安场景 + `legacy_network` → legacy_temp + legacy_network 约束激活

### End-to-End
```bash
uv run pytest \
  tests/test_constraints/test_city_mode.py \
  tests/test_constraints/test_legacy_temp.py \
  tests/test_constraints/test_legacy_network.py \
  tests/test_analysis/test_revenue.py \
  tests/test_analysis/test_diagnostics.py \
  tests/test_analysis/test_route_compare.py \
  tests/test_api/test_compare.py \
  tests/test_api/test_diagnostics.py \
  -v
```

## Competition Narrative

答辩时的技术叙事：

1. **场景定义**：我们识别了三类城市场景（北方大城市/小县城/南方新兴城市），每类有不同的约束组合——北方大城市保留 CHP 同时限制分布式比例，小县城以热泵为主，南方新建城市全类型可用。

2. **温度对口**：已实现梯级利用（C14），高品位热源先供高温需求再供低温；低温热源接入高温管网时自动折算有效出力。

3. **利旧匹配**：管网输送能力作为硬约束，新热源出力不能超过既有管网剩余容量——这是存量改造场景的核心物理约束。

4. **三路线对比**：同一城市可对比大热网/区域供热/分布式电气化的成本-排放 Pareto，用数据说明"三种路线叠加并存"的判断。

5. **服务转型**：从按面积收费到按热量收费/两部制的收入模型分析，量化"按需供热服务"的盈利潜力。
