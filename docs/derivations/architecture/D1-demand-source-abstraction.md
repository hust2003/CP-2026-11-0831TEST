# D1 -- 需求源抽象：LP-only 调度与数据驱动基线的主动对比

> 与架构决策的对应关系：architecture-overall.md §7.6（需求端抽象），归档 INSIGHTS §1（数据驱动集成），CLAUDE.md §"LP-only scheduling with active comparison"

## 1. 设计背景与问题

ThermaNexus 面向三类供热场景——北方既有管网改造、北方小城市清洁供暖、南方新建规划——竞赛方提供的数据形式不确定：可能是 SCADA 历史运行数据，也可能是建筑几何信息加气象边界条件。需求端的数据获取方式不同，但优化层需要统一接口：投资 LP 和运行 LP 均以 `demand[t, z]`（逐时逐区热需求矩阵）为唯一输入，不应因数据来源不同而改变模型结构。

更深层的问题在调度侧：如果 SCADA 数据足以训练数据驱动调度器（如强化学习策略网络、模仿学习控制器），为什么仍坚持 LP-only 的调度框架？这是答辩中最可能被质疑的设计选择之一。回答需要区分两个层面：需求侧建模——数据驱动方法天然适合，应给予一等公民地位；调度侧决策——显式物理约束是刚需，LP 是正确性保证而非性能妥协。

因此设计目标有二：(a) 建立统一的 `DemandSource` 抽象基类，使物理建模、历史数据、混合标定三种需求生成路径在优化层不可区分；(b) 通过主动对比而非静默缺失来论证 LP-only 调度的工程合理性——`benchmarks.py` 将 LP 调度与数据驱动基线（持续性预报 + 规则调度）在相同场景下对比，量化可行性违规和成本差距。

## 2. 候选方案与评估

### 方案 A：纯物理建模（1R1C only）

所有建筑集群均以 1R1C 模型生成需求——需要建筑围护结构参数、气象驱动、内部得热作息。这是当前 `PhysicsDemandSource` 的实现路径。

**优势**：模型透明，可对未建成建筑做反事实推理（"如果此地新建居住区，需多少热？"）；参数物理可解释，便于灵敏度分析。

**劣势**：当 CABR 提供大量历史 SCADA 数据时，纯物理建模浪费已有信息；1R1C 对既有建筑的参数标定误差（U-value 不确定性 ~20-30%）可能超过 SCADA 数据的测量噪声（~2-5%）。在已有精确历史数据的情况下，执意使用物理模型相当于主动降低需求端精度。

**被拒原因**：不是被拒，而是被限定为三种实现之一——纯物理建模适用于绿地规划和无数据场景，但不应是唯一选项。

### 方案 B：纯数据驱动需求预测（时序预测 + 调度 RL）

需求端使用 LSTM/Transformer 从历史负荷和气象特征预测逐时需求，调度端使用强化学习策略网络输出热源出力和储热充放决策。两端均为数据驱动，无显式物理模型。

**优势**：端到端训练，无需手动编码物理方程；在训练分布内可能达到高精度。

**劣势**（致命）：
1. **反事实推理不可行**：投资规划问"如果新增一台水源热泵和一座坑式储热，系统如何运行？"历史数据中该技术配置从未出现——数据驱动策略无法泛化到训练分布外的系统拓扑。
2. **物理可行性无保证**：热平衡（∑ source_i = demand + loss + storage_charge）是硬守恒律，不是可学习的经验相关性。数据驱动调度器在未见过的寒潮日可能违反热力学第一定律——交叉验证的 MSE 低但物理上不可行。
3. **竞赛评分导向**：评分标准明确奖励"源-网-荷-储全环节"的显式建模——在黑箱策略中隐式编码四个环节，在评审透明度上严格劣于可逐项检查的 LP 约束工厂。

**被拒原因**：调度侧的数据驱动方案被拒绝——需求侧的数据驱动是互补的（`HistoricalDemandSource`），但调度侧必须保留显式物理约束。

### 方案 C：混合路径（物理需求 + LP 调度 + 数据驱动基线主动对比）

需求端：`DemandSource` ABC 统一三种实现——物理 1R1C、历史 SCADA、混合标定。调度端：LP-only——投资 LP 和运行 LP 的所有约束（热平衡、储热动态、管网水力、㶲级联）显式编码为线性约束。论证策略：不声称 LP 优于所有可能的数据驱动方法，而是主动构建数据驱动基线（持续性预报 + 规则调度），在同一场景下运行对比，量化可行性违规（热失衡超阈值小时数）和成本差距。

**优势**：
1. 需求端平等对待三种数据源，不预设数据丰富程度。
2. 调度侧保留显式物理约束——任何技术配置（已部署或假想的）均可保证热力学可行性。
3. "LP-only"从防御性声明转化为实证演示——报告可声称"LP 调度以低于数据驱动启发式 X% 的成本实现零物理可行性违规"。
4. 当 CABR 提供数据后，`HistoricalDemandSource` + `benchmarks.py` 即可产出可量化的对比结论。

**劣势**：`benchmarks.py` 需要维护一个额外的规则调度器实现（~200 行），增加代码库规模。

**选择**：方案 C。这是 CLAUDE.md 和归档 INSIGHTS §1 中已记录的当前设计。

## 3. 所选方案的形式化论证

### 3.1 需求源抽象的完备性

设需求矩阵 $D \in \mathbb{R}^{|T| \times |Z|}$，其中 $D_{t,z}$ 为时段 $t$、区域 $z$ 的净热需求（正值 = 需供热，负值 = 建筑向管网回热）。

**定义 1**（DemandSource 完备性）：`DemandSource` 抽象基类的方法签名 `get_demand(timestamps, zones, weather, building_params) → D` 是完备的，当且仅当优化层仅需 $D$ 和物理约束即可完成调度决策，不需 $D$ 的生成来源信息。

**命题 1**（完备性成立）：$D$ 是优化层与数据层的唯一接口。LP 的热平衡约束为：

$$\sum_{i \in I} Q_{i,t,z} + \sum_{e=(u,v): v=z} Q_{e,t}^{\text{in}} - \sum_{e=(z,w)} Q_{e,t}^{\text{out}} + \sum_{s} (Q_{s,t}^{\text{dis}} - Q_{s,t}^{\text{ch}}) = D_{t,z} \quad \forall t, z \tag{1}$$

其中左端全部为 LP 决策变量（热源出力 $Q_i$、管段传输 $Q_e$、储热充放 $Q_s$），右端 $D_{t,z}$ 是唯一的"外部输入"。无论 $D_{t,z}$ 来自物理 1R1C 求解、SCADA 预处理还是混合标定，方程 (1) 的结构不变。因此 `DemandSource` 返回的 $D$ 满足完备性。

### 3.2 LP 调度的可行性保证

**定义 2**（物理可行性）：调度解 $\{Q_{i,t,z}, Q_{e,t}, Q_{s,t}\}$ 是物理可行的，当且仅当它满足：(a) 热平衡方程 (1) 对 $\forall t, z$；(b) 储热 SOC 动态约束（能量守恒递推）；(c) 管网传输约束（质量守恒 + 水力可行域）；(d) 供温可行性约束（㶲级联匹配）。

**命题 2**（LP 的可行性保证）：若投资 LP / 运行 LP / MPC LP 对给定 $D$ 返回 `status="ok"`，则对应的解对当前技术配置是物理可行的。

*论证*：LP 的约束矩阵 $A$ 显式编码了定义 2 中的四项条件——它们以等式或不等式约束形式存在于模型中，HiGHS 的单纯形法寻找满足所有约束的可行解。若返回 `ok`，则存在满足 $Ax = b, x \geq 0$ 的解 $x^*$。$x^*$ 的每个分量对应物理变量（热源出力、管段流量、储热充放率），每个约束对应一条物理定律（能量守恒、质量守恒、设备出力限）。解因此满足所有显式编码的物理条件。$\square$

**命题 3**（数据驱动调度的可行性缺口）：存在技术配置 $\mathcal{C}'$ 和天气序列 $W'$，使得在 $(\mathcal{C}', W')$ 下训练的数据驱动调度策略产生的解物理不可行。

*构造性证明*：取 $\mathcal{C}'$ 为含一座 CHP（min load 40%）和一台热泵的系统，训练数据中 CHP 出力从未低于 50%。在极端低需求日（如初冬 $W'$：$T_{\text{out}} = 8°C$），总需求仅需 CHP min load 的 30%。数据驱动调度器未曾见过此组合——它可能输出 CHP 出力 45%（低于 min load 40% 但仍高于训练分布的下界 50%，模型线性外推不可靠），而物理约束要求 CHP 出力 $\geq 0.4 \cdot Q_{\text{CHP}}^{\text{max}}$。LP 通过显式容量约束天然拒绝此不可行解。$\square$

### 3.3 对比论证的统计有效性

`benchmarks.py` 对同一场景（相同 $D$、相同技术配置、相同气象）运行两个调度器：

- **LP 调度**：求解运行 LP（目标 min cost，约束全集）。
- **基线调度**：持续性预报（$t+1$ 需求 = $t$ 需求） + 规则调度（优先级：CHP 基荷 → 热泵跟随 → 燃气锅炉调峰 → 储热平衡）。

输出三个指标：
1. **可行性违规率**：$\frac{1}{|T| \cdot |Z|} \sum_{t,z} \mathbf{1}[|\text{balance error}_{t,z}| > 1\text{ kW}]$ ——物理不可行的小时占比。
2. **舒适违规率**：$\frac{1}{|T| \cdot |Z|} \sum_{t,z} \mathbf{1}[T_{\text{indoor}, t,z} \notin [18, 22]°C]$ ——室温越界小时占比。
3. **成本差距**：$\frac{C_{\text{baseline}} - C_{\text{LP}}}{C_{\text{LP}}} \times 100\%$ ——额外年化成本百分比。

**命题 4**（对比的统计意义）：若基线调度产生正可行性违规率而 LP 调度为零，则数据驱动调度器的物理不可行性不是偶然事件，而是缺乏显式约束的系统性结果。若基线调度的成本差距为正（假设无可行性违规时），则 LP 的经济价值可量化——LP 找到了规则调度遗漏的更优调度决策。

## 4. 接口契约与实现约束

### 4.1 DemandSource ABC

```python
from abc import ABC, abstractmethod
import numpy as np

class DemandSource(ABC):
    @abstractmethod
    def get_demand(
        self,
        timestamps: list[pd.Timestamp],
        zones: list[str],
        weather: WeatherData | None = None,
        building_params: dict[str, BuildingParams] | None = None,
    ) -> np.ndarray:
        """Return demand array of shape (len(timestamps), len(zones)) in MW."""
        ...
```

**强制要求**：
- 返回数组的 `dtype` 必须是 `np.float64`，shape 严格为 `(n_timesteps, n_zones)`。
- 负值表示建筑向管网回热（4GDH 产消者范式），调用方不得钳位为 0。
- `weather` 和 `building_params` 对 `HistoricalDemandSource` 可为 `None`——该类直接从 SCADA 文件读取，但方法签名保留这些参数以保持接口统一。
- 所有三种实现必须处理供暖季的完整时间范围（北方 3624h / 南方 2544h），不得假设特定起始月。

### 4.2 调度 LP 的封闭性

优化层（`optimization/investment.py`, `optimization/operation.py`）不得：
- 导入任何 `DemandSource` 子类——只能导入抽象基类用于类型注解。
- 在 LP 模型构建中调用 `get_demand()`——$D$ 由调用方（`api/routes/optimize.py` 或 CLI `scripts/run_all.py`）预先计算并作为参数传入。
- 根据 `demand_source` 配置字段做条件分支——LP 模型构建完全不知 $D$ 的来源。

### 4.3 benchmarks.py 的独立性

`benchmarks.py` 不得：
- 依赖 `thermanexus.control` 或任何神经网络代码——它是纯 LP + 规则调度器。
- 修改传入的技术配置——对比必须在完全相同的场景参数下进行。
- 使用 `mip_gap` 或任何 MILP 特定参数——对比双方均为纯 LP + 规则调度。

### 4.4 配置字段

`ScenarioConfig` 中新增（或确认已有）字段：

```json
{
  "demand_source": "physics" | "historical" | "hybrid",
  "demand_source_config": {
    "scada_path": "/path/to/scada.parquet",  // 仅 historical/hybrid
    "calibration_method": "least_squares"     // 仅 hybrid
  }
}
```

## 5. 参考与交叉引用

### 架构决策

- `architecture-overall.md` §7.6——需求端抽象与 LP-only 调度选择的原始记录
- `architecture-overall.md` §7.4——建筑原型系统（`DemandSource` 的物理路径依赖建筑原型）
- CLAUDE.md §"LP-only scheduling with active comparison"——`benchmarks.py` 的设计目标
- 归档 INSIGHTS §1——数据驱动集成策略的完整论述

### 算法推导

- 推导 01（分段线性化误差传播）——LP 模型精度的量化上限，也是 `benchmarks.py` 中 LP 调度误差的理论参照
- 推导 03（两阶段分解）——投资 LP 与运行 LP 的分工，需求矩阵在两级中均以 $D_{t,z}$ 形式消费

### 物理推导

- 推导 A1（1R1C 建筑热动态）——`PhysicsDemandSource` 的核心物理引擎
- 推导 A2（建筑原型参数）——原型分类的物理依据，`HybridDemandSource` 的标定起点

### 外部文献

1. **Marquant, J. F., Evins, R., & Carmeliet, J.** (2017). Reducing computation time with a rolling horizon approach applied to a MILP formulation of multiple urban energy hub system. *Applied Energy*, 114, 859--868. 时间聚合的精度损失 <1%——支撑运行 LP 使用全时序而非聚合的代表日。
2. **Verhelst, C., Logist, F., Van Impe, J., & Helsen, L.** (2012). Study of the optimal control problem formulation for modulating air-to-water heat pumps. *Energy and Buildings*, 45, 1--14. COP 作为供温和环境温度的函数——规则调度基线中 COP 值的取值依据。

### 内部文档

- `thermanexus/data/demand_source.py`——`DemandSource` ABC 与三种实现的代码位置
- `thermanexus/optimization/benchmarks.py`——LP vs 数据驱动基线的对比脚本
- `thermanexus/optimization/constraints.py`——`add_thermal_balance`（约束 #2）消费 $D_{t,z}$ 的代码位置

---

*本推导用于竞赛报告附录 D.1。需求源抽象的论证回答了"为什么不用纯数据驱动调度"的评审质疑，benchmarks.py 的量化对比使此回答从理论辨析上升到实证支撑。*
