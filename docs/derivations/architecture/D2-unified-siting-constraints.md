# D2 -- 统一空间选址约束：GIS 信息作为 LP 输入而非展示装饰

> 与架构决策的对应关系：architecture-overall.md §7.7（统一空间选址约束），CLAUDE.md §"Unified spatial siting constraints"，归档 INSIGHTS §1（统一空间选址约束部分）

## 1. 设计背景与问题

区域供热规划天然是空间决策问题——热源部署受地理和物理条件约束：太阳能集热器需要可用屋顶或地面面积，水源热泵需要邻近河流/湖泊/污水干管，工业余热回收需要工厂在合理输送距离内，含水层储热（ATES）需要水文地质条件适宜，钻孔储热（BTES）需要适当地下岩土结构。

传统工程方法为每种受空间约束的技术单独编写约束条件——太阳能集热器的面积上限、水源热泵的取水条件、ATES 的含水层可用性各为一条独立约束。此做法产生三个问题：(a) 每增加一种空间受限技术，`constraints.py` 的 `add_siting_constraints` 工厂需新增条件分支和参数读取逻辑——代码碎片化随技术目录扩展而加剧；(b) 约束条件散落在代码中，场景 JSON 中无法集中查看一个 zone 的"空间许可清单"；(c) 前端展示空间约束时需要从多条约束反推"此 zone 能建什么"——需要维护与后端约束逻辑一致的前端推导链。

统一空间选址约束的设计目标：将每个 zone 的空间准入条件集中编码为一个 `SitingConstraints` Pydantic 模型，约束工厂读取此模型自动生成所有技术的容量上界——新增技术仅需在模型中加一个字段，LP 代码零变更。GIS 成为决策输入而非可视化装饰——前端渲染空间许可的热力图（哪些 zone 可承载哪些技术），后端 LP 透明地遵从这些约束。

## 2. 候选方案与评估

### 方案 A：分散约束——每技术单独 `add_solar_siting`, `add_water_source_siting`, ...

每种空间受限技术的约束逻辑独立编写：`add_solar_siting(model, config)` 从 `config.spatial.zones[z].solar_area_available` 读取面积上限，`add_water_source_siting(model, config)` 从 `config.spatial.zones[z].water_body_distance` 判断水源可用性，以此类推。

**优势**：每类约束的逻辑独立，可针对特定技术做精细处理（如水源热泵不仅需要布尔"可用/不可用"，还需限制最大取水量）。

**劣势**：
1. **代码碎片化**：8 种热源 + 4 种储热中有 7 类受空间约束（CHP 和燃气锅炉除外），产生 7 个独立工厂函数，总计 ~200 行重复的参数读取和变量设置代码。
2. **扩展成本线性增长**：新增一种空间受限技术（如深层地热）需新增一个工厂函数、在 `constraints.py` 的约束注册列表中新加一项、在场景 JSON schema 中新加字段、在前端类型定义中新加对应的 TypeScript 接口。
3. **场景 JSON 的空间信息分散**：太阳能限制在 `zones[z].solar` 下，水源限制在 `zones[z].water` 下——没有统一的"此 zone 的空间档案"视图。

**被拒原因**：不满足"新增空间约束仅需在配置中加字段——零 LP 代码修改"的架构目标。

### 方案 B：GIS 预筛——在优化前通过 GIS 模块预先剔除不可用技术

在 `thermanexus/data/` 下引入 GIS 预处理层：对每个 zone，叠加空间数据层（日照面积、水网、含水层分布、地质图）→ 输出"可用技术清单"→ 投资 LP 仅优化清单中的技术。

**优势**：LP 规模减小（不可用技术从变量列表中移除），GIS 逻辑与 LP 逻辑完全解耦。

**劣势**：
1. **不可逆的信息损失**：如果"可用"是连续量（如太阳能上限 50 MW，不是"有无"），布尔筛选丢弃了容量上限信息。
2. **GIS 成为硬依赖**：在没有 GIS 数据的开发/测试环境中，必须提供 mock GIS 层——增加了环境和配置复杂度。
3. **二进制决策难调节**：如果评审问"太阳能上限从 50 MW 变成 30 MW 系统如何变化？"——方案 B 下需重新运行 GIS 预筛和 LP，而非简单修改场景 JSON 中的数值。

**被拒原因**：GIS 应是约束来源而非决策门槛——空间信息提供"上限"而非"准入"。

### 方案 C：Python 字典映射——zone 的 siting 存为 dict，约束工厂逐键迭代

不使用 Pydantic 模型，而是将 `siting` 存为 Python `dict`（`solar_max_mw: float, water_source_available: bool, ...`），工厂函数以 `for key, value in siting.items()` 循环生成约束。

**优势**：零依赖（无需 Pydantic），新增字段不需修改任何 Python 类定义。

**劣势**：
1. **无类型安全**：`value` 的类型任意——拼写错误（`soler_max_mw`）在运行时静默跳过而非在 JSON 加载时报错。
2. **无文档自描述**：dict 无字段级别的描述和默认值——开发者需要阅读工厂函数代码才知道有哪些可用的键。
3. **与 ScenarioConfig 的 Pydantic 体系不一致**：场景 JSON 的其他部分（technologies、economic、network）均使用强类型 Pydantic 模型，`siting` 用裸 dict 违反一致性。

**被拒原因**：在已有 Pydantic 体系下退回到弱类型 dict 是不必要的类型安全性降级。

### 方案 D：统一 Pydantic SitingConstraints（所选方案）

每个 zone 携带一个 `SitingConstraints` Pydantic 模型，字段覆盖所有空间受限技术的容量上限或布尔可用性：

```python
class SitingConstraints(BaseModel):
    solar_max_mw: float = 0.0       # 可用屋顶/地面面积 × 集热器功率密度
    water_source_available: bool = False  # 是否邻近河流/湖泊/污水干管（≤5 km）
    waste_heat_max_mw: float = 0.0  # 邻近工业余热源的最大可回收功率
    aquifer_available: bool = False  # 浅层含水层是否适合 ATES
    borehole_available: bool = False # 地下岩土是否适合 BTES（非喀斯特、非高地下水流速）
```

约束工厂 `add_siting_constraints(model, config)` 遍历所有 zone，读取其 `siting` 对象，统一生成容量上界：

```python
for z in config.zones:
    s = z.siting
    model.x_solar[z].setub(s.solar_max_mw)
    model.x_water_source_hp[z].setub(
        s.water_source_available * MAX_WATER_SOURCE_HP_MW_PER_ZONE
    )
    model.x_waste_heat[z].setub(s.waste_heat_max_mw)
    model.x_ates_cap[z].setub(s.aquifer_available * MAX_ATES_MW_PER_WELLFIELD)
    model.x_btes_cap[z].setub(s.borehole_available * MAX_BTES_MW_PER_FIELD)
```

**优势**：已在 §3 的形式化论证中详细展开。

**选择**：方案 D。这是 CLAUDE.md §"统一空间选址约束"中已记录的当前设计。

## 3. 所选方案的形式化论证

### 3.1 选址约束的统一形式

**定义 1**（选址指示器）：对技术 $i$ 和区域 $z$，定义二值选址指示器 $I_{i,z} \in \{0, 1\}$，其中 $I_{i,z} = 1$ 当且仅当 zone $z$ 满足技术 $i$ 所需的所有空间前提。

**定义 2**（统一选址约束）：对任意技术 $i$，其在 zone $z$ 的容量上限由下式给出：

$$0 \leq x_{i,z}^{\text{cap}} \leq I_{i,z} \cdot M_i^{(z)} \tag{1}$$

其中 $M_i^{(z)}$ 是技术 $i$ 在 zone $z$ 的物理最大可安装容量（由面积、资源潜力、输送距离等确定）。当 $I_{i,z} = 0$ 时，$x_{i,z}^{\text{cap}}$ 被强制为 0；当 $I_{i,z} = 1$ 时，上限为 $M_i^{(z)}$。

**命题 1**（统一形式的完备性）：所有当前和可预见的空间受限技术，其选址约束均可表达为式 (1) 的形式。

*验证*（逐技术）：

| 技术 | $I_{i,z}$ 的来源 | $M_i^{(z)}$ 的来源 |
|:--|:--|:--|
| 太阳能集热 | `solar_max_mw > 0` | `solar_max_mw`（面积 × 功率密度） |
| 水源热泵 | `water_source_available` | 固定值（单 zone 可取水量上限） |
| 工业余热 | `waste_heat_max_mw > 0` | `waste_heat_max_mw`（工厂排热量） |
| ATES | `aquifer_available` | 固定值（单井场回灌/抽取上限） |
| BTES | `borehole_available` | 固定值（钻孔场地热容量上限） |

对没有空间约束的技术（CHP、燃气锅炉、电锅炉、生物质锅炉、空气源热泵、水箱储热、坑式储热），$I_{i,z} \equiv 1$ 对所有 $z$——选址约束退化为技术自身的物理容量上限，式 (1) 自动退化。$\square$

### 3.2 选址约束不破坏 LP 凸性

**命题 2**（选址约束的凸性保持）：式 (1) 是 $x_{i,z}^{\text{cap}}$ 上的线性不等式约束。将其加入 LP 约束矩阵 $A$ 不改变问题的凸性（LP 是凸优化问题的特例）。

*论证*：式 (1) 等价于 $x_{i,z}^{\text{cap}} \leq I_{i,z} \cdot M_i^{(z)}$ 和 $x_{i,z}^{\text{cap}} \geq 0$，两者均为线性不等式。在投资 LP 的标准形 $\min c^T x \text{ s.t. } Ax = b, x \geq 0$ 中，将上界并入变量定义域（单纯形法的上界技术）或转为显式不等式——均不破坏线性结构。$\square$

**命题 3**（零容量技术的隐式消除）：当 $I_{i,z} = 0$，$x_{i,z}^{\text{cap}} = 0$，投资 LP 的目标函数中与该技术相关的固定 CAPEX 项归零。逐时运行变量 $x_{i,z,t}^{\text{op}}$ 的上界也由容量约束 $x_{i,z,t}^{\text{op}} \leq x_{i,z}^{\text{cap}}$ 强制为 0——该技术在整个优化中消失。这不需要从变量索引中显式删除该技术——零容量通过 LP 约束自动传播。

### 3.3 SitingConstraints 作为 GIS 层的因式化表示

**命题 4**（GIS 映射的一一对应）：`SitingConstraints` 的每个字段对应恰好一个 GIS 叠加层。

| 字段 | GIS 数据源 | 空间操作 |
|:--|:--|:--|
| `solar_max_mw` | 建筑物足迹 + 日照辐射层 | 可用屋顶面积 = 建筑足迹 × 日照遮挡因子 × 屋顶利用率 → 乘集热器功率密度得 MW |
| `water_source_available` | 水系缓冲层（5 km） | zone 质心到最近河流/湖泊/污水干管距离 ≤ 5 km → `true` |
| `waste_heat_max_mw` | 工业设施点 + 管网可达性 | 输送半径内工厂的排热量（由工厂行业和规模估算）求和 |
| `aquifer_available` | 水文地质图（含水层分布 + 渗透系数） | 含水层厚度 > 10 m, 渗透系数 $K \in [10^{-4}, 10^{-2}]$ m/s → `true` |
| `borehole_available` | 工程地质图（岩性 + 地下水流速） | 非喀斯特、地下水流速 < 50 m/yr、钻孔深度 < 200 m → `true` |

因此前端可逐字段渲染空间许可图——每个 zone 的 `siting` 对象是 GIS 分析的结果摘要，无需在前端重新执行空间操作。GIS 处理在数据预处理阶段完成（`thermanexus/data/` 或独立的 GIS 脚本），输出为填充好的 `SitingConstraints` 字段——LP 模型仅消费处理后的数值。

### 3.4 扩展性：新增空间受限技术

**命题 5**（零 LP 代码变更扩展）：若未来新增一种空间受限技术（如深层地热——需要地温梯度 > 30 K/km），仅需：(a) 在 `SitingConstraints` 中新增字段 `geothermal_available: bool = False`；(b) 在 `add_siting_constraints` 的循环体中新增一行容量上界设置（~1 行）；(c) 在场景 JSON schema 中新增对应键。总变更量 <5 行 Python + 1 个 Pydantic 字段 + 1 个 JSON schema 键。约束工厂的迭代结构（遍历 zone、读取 siting、设置上界）无需结构性修改。

对比方案 A（分散约束），此操作的变更量从 ~40 行（新的工厂函数 + 注册 + 前端接口）降为 ~5 行。

## 4. 接口契约与实现约束

### 4.1 SitingConstraints Pydantic 模型

```python
from pydantic import BaseModel, Field

class SitingConstraints(BaseModel):
    solar_max_mw: float = Field(default=0.0, ge=0.0,
        description="Maximum solar thermal capacity installable [MW]. "
                    "Product of available roof/ground area [m²] × "
                    "collector power density [MW/m²].")
    water_source_available: bool = Field(default=False,
        description="Whether zone centroid is within 5 km of a suitable "
                    "water body (river, lake, or wastewater trunk).")
    waste_heat_max_mw: float = Field(default=0.0, ge=0.0,
        description="Maximum recoverable industrial waste heat within "
                    "transport radius [MW].")
    aquifer_available: bool = Field(default=False,
        description="Whether a shallow aquifer suitable for ATES exists. "
                    "Requires thickness >10 m and K ∈ [1e-4, 1e-2] m/s.")
    borehole_available: bool = Field(default=False,
        description="Whether subsurface conditions are suitable for BTES. "
                    "Excludes karst, high groundwater flow (>50 m/yr).")
```

**强制要求**：
- 所有 `float` 字段必须有 `ge=0.0` 非负约束。
- 默认值必须为零/假——缺失 GIS 数据时系统保守地禁用所有空间受限技术（退化到仅非空间受限技术的基准场景）。
- 新增字段不得破坏已有字段的默认行为——向后兼容。

### 4.2 add_siting_constraints 工厂

约束工厂（`thermanexus/optimization/constraints.py`，约束 #10）的接口：

```python
def add_siting_constraints(
    model: ConcreteModel,
    config: ScenarioConfig,
) -> None:
    """Add per-zone per-technology capacity upper bounds from siting data.

    For each zone z and each spatially-constrained technology i:
        model.cap[i, z].setub(I[i, z] * M_max[i, z])

    Technologies without spatial constraints are unaffected.
    """
```

**强制要求**：
- 工厂不得假设 `SitingConstraints` 的具体字段列表——遍历方式应兼容未来新增字段（使用 `getattr(siting, field, default)` 或等效的防御性访问）。
- 若 zone 缺少 `siting` 对象（旧版场景 JSON 的向后兼容），所有空间受限技术的上限设为 0（保守禁用）。
- 容量上限的覆盖不得影响非空间受限技术——`add_capacity_constraints`（约束 #1）管理通用容量上限，`add_siting_constraints`（约束 #10）仅施加更紧的空间约束。

### 4.3 工厂执行顺序

`add_siting_constraints` 必须在 `add_capacity_constraints` 之后调用——因为 `setub` 覆盖已有上界。完整调用顺序：

1. `add_capacity_constraints`（约束 #1）——设置物理容量上限（技术上限 × zone 通用容量）。
2. `add_siting_constraints`（约束 #10）——收紧空间受限技术的上限（若 `I_{i,z} = 0`，收紧至 0）。
3. 后续约束可进一步收紧（如 retrofit 的最低负荷约束不影响容量上界）。

### 4.4 前端渲染合同

前端（`frontend/types/scenario.ts`）中的 `SitingConstraints` 接口必须 mirror Pydantic 模型：

```typescript
export interface SitingConstraints {
  solar_max_mw: number;
  water_source_available: boolean;
  waste_heat_max_mw: number;
  aquifer_available: boolean;
  borehole_available: boolean;
}
```

网络编辑器（`components/network/NetworkEditor.tsx`）可据此渲染空间许可信息——每个 zone 节点的 tooltip 显示"太阳能: 50 MW | 水源: 否 | 余热: 30 MW | ATES: 是 | BTES: 否"。

## 5. 参考与交叉引用

### 架构决策

- `architecture-overall.md` §7.7——统一空间选址约束的原始决策记录
- `architecture-overall.md` §7.8——GIS 驱动管段生成（`siting` 字段的并行设计——两者共同使 GIS 成为决策输入）
- CLAUDE.md §"Unified spatial siting constraints"——`siting` 对象的设计动机与实现概述
- 归档 INSIGHTS §1——将统一选址列为五项架构策略之一

### 算法推导

- 推导 04（层级分解误差边界）——空间分解（图 + 树）的误差分析，`siting` 约束作用于图层的每个节点
- 推导 10（GIS 驱动管段候选生成）——管段层面的空间约束（道路/河流过滤），与节点层面的 `siting` 约束互补

### 物理推导

- 推导 B3（太阳能集热器模型）——`solar_max_mw` 的物理来源（面积 × 功率密度）
- 推导 B5（余热 + 电锅炉模型）——`waste_heat_max_mw` 的物理来源（工厂排热量估算）
- 推导 D1（储热能量平衡）——ATES/BTES 的物理模型，说明为什么两者需要空间准入

### 外部文献

1. **CJJ/T 34-2022** 城镇供热管网设计标准。§5.2 管网布置原则——管线沿道路敷设、避让障碍物。这是 GIS 管段生成（推导 10）中道路过滤原则的规范来源，也是选址约束中"输送距离"参数（5 km 水源缓冲）的工程依据。
2. **GB 55015-2021** 建筑节能与可再生能源利用通用规范。§5.4 太阳能热利用——集热器安装面积的建筑学约束（屋顶承载力、遮挡角）。`solar_max_mw` 的规范上限来源。

### 内部文档

- `thermanexus/config/scenario.py`——`SitingConstraints` Pydantic 模型定义
- `thermanexus/optimization/constraints.py`——`add_siting_constraints`（约束 #10）的代码位置
- `frontend/types/scenario.ts`——TypeScript mirror 的 `SitingConstraints` 接口
- `config/default.json`, `small_city_clean.json`, `southern_new_build.json`——三个预设场景中 `siting` 对象的实际填充

---

*本推导用于竞赛报告附录 D.2。"统一空间选址约束"论证了为什么将 GIS 信息组织为 per-zone Pydantic 模型优于分散的逐技术约束——新增技术仅需 ~5 行代码变更而非 ~40 行。*
