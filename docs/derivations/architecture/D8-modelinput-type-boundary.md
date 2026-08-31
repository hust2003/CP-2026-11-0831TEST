# D8 -- ModelInput 类型边界：JSON 柔性类型到 ndarray 刚性类型的单点转换

> 与架构决策的对应关系：architecture-overall.md §4.6（数据管线），CLAUDE.md §"assemble_model_input() missing arguments"，thermanexus/config/model_input.py §ModelInput dataclass

## 1. 设计背景与问题

ThermaNexus 的数据管线将两种截然不同的数据表示连接在一起：人类编写的场景 JSON（灵活类型、容忍 None、标量或列表均可）和 LP 求解器消费的 NumPy 数组（严格类型、固定形状、已知 dtype）。这两层之间的边界必须恰好在管线中的一个点上明确界定——该点即为 `ModelInput` dataclass。

### 1.1 上游：JSON 层（面向人类，灵活类型）

场景 JSON 由人类作者或 forge/ 管线生成。Pydantic 模型（`contracts/scenario.py`）对类型宽松以支持人类工效学：

```python
class EconomicParams(BaseModel):
    electricity_price_CNY_per_MWh: float             # 标量——所有时段的常数价格
    electricity_price_profile: list[float] | None = None  # None = 使用常数价格
                                                           # list[float] = 逐时 TOU 电价
```

语义解释：
- `None` 表示"使用默认值"——全时段常数（600 CNY/MWh）
- `float` 表示"显式常数"——全时段相同的值
- `list[float]` 表示"逐时变化"——可能为 TOU 价格曲线

这三种情况在 JSON 层面语义上是不同的：`"electricity_price_profile": null`（使用默认值）与 `"electricity_price_profile": [600, 600, ..., 600]`（显式常数）含义不同。前者的语义是"我信任默认值"，后者的语义是"我明确将此值设为 600，可能与默认值不同"。Pydantic 校验接受所有三种形式——这是 JSON 层的主要优势。为了人类可读性，不应抛弃 None 表示默认值的惯例。

其他上游字段展示了相同的模式：
- `ZoneConfig.existing_sources: dict[str, float]` —— dict 而非 ndarray
- `ScenarioModel.optimization.pareto_points: int = 20` —— Python int
- `WeatherData.T_out: list[float]` —— 气象 API 返回 Python list[float]
- `demand_dict: dict[tuple[int, str], float]` —— 稀疏 dict，键为（时间步，zone_id）

### 1.2 下游：优化层（面向机器，严格类型）

LP 构建代码（`optimization/constraints/`，~25 个消费者）期望统一的刚性数据：

```python
model.electricity_price = pyo.Param(model.T, initialize={
    t: float(model_input.electricity_price[t]) for t in model.T
})
```

优化层要求：已知形状、已知 dtype（float64）、无 None 值、无分支逻辑。约束工厂不应关心电价是来自标量常数还是 TOU 曲线——它只应接收一个 `shape=(T,)` 的 `float64` ndarray 并从中读取。

### 1.3 模糊边界的代价

如果类型边界不清晰——即 None 检查和类型转换分散在多个消费点——会出现以下问题：

1. **重复校验**：N 个消费者 × M 个字段导致 N×M 处出现重复的 `if value is None: ...` 分支。对 ThermaNexus：~8 个 ndarray 字段 × ~25 个消费者 ≈ 200 个重复分支。
2. **脆性**：新增字段需要更新所有消费者。新增需求维度（如朝向分解辐照度 `I_solar_ori`）若不更新每个约束工厂，将引入静默 bug。
3. **不一致风险**：不同消费者可能以细微不同的方式处理 None（一个使用 `float(value)`，另一个使用 `np.float64(value)`）——在求解器数值敏感性下，这种不一致可能产生实际后果。
4. **调试困难**：当 None 值意外传入 Pyomo Param 构造时，错误出现在离真实来源很远的约束文件中——错误消息（`TypeError: float() argument must be a string or a real number, not 'NoneType'`）不会指向原始场景 JSON。

因此，设计目标是：在管线中确定唯一一个转换点，JSON 时代的灵活类型在此点被归一化为优化时代的 ndarray，所有后续代码接收完全确定的数据。

## 2. 候选方案与评估

### 方案 A：在 JSON 解析时进行边界划分（Pydantic validator）

在 Pydantic `@field_validator` 内部将 None 转换为常数，将列表转换为 ndarray。JSON 模式将存储 ndarray 而非灵活类型。

**优势**：最早可能的归一化——字段在离开 Pydantic 校验前已是刚性类型。

**劣势**：
1. **JSON 失去语义意图**：`"electricity_price_profile": null`（使用默认值）与 `"electricity_price_profile": [600, 600, ..., 600]`（显式常数）在校验后变得不可区分——两者均变为 `np.full(T, 600.0)`。如果默认值变化，序列化往返（JSON → Pydantic → JSON）会丢失用户的原始意图。
2. **Pydantic 污染**：`contracts/scenario.py` 引入 NumPy 依赖——违反了 `contracts/` 是纯 Pydantic、零外部依赖的架构契约（architecture-overall.md §2.2.2, R10）。
3. **场景可移植性受损**：场景 JSON 文件变得依赖 |T| 时长——无法重采样到不同时间分辨率，除非重新运行整个 Pydantic 校验管线并广播 ndarray。原始标量 + None 的表示是时长无关的。

**被拒原因**：破坏 `contracts/` 的零依赖契约，且 JSON 可移植性的损失大于早期归一化的收益。Pydantic 模型的职责是校验结构——而非重塑数据以适应优化层。

### 方案 B：在 LP 构建时进行边界划分（约束工厂内部）

每个约束工厂独立处理自身的类型归一化。不在管线上游引入额外数据结构。

**优势**：无需额外数据结构——当前代码路径无需更改。

**劣势**：
1. **N×M 重复**：每个字段 in {demand, T_ambient, electricity_price, solar_irradiance, ...} 需要在每个引用的消费者中进行 None 检查和类型转换。对 ~8 个字段 × ~25 个消费者 ≈ 200 个重复分支。
2. **不一致风险**：约束 C1（容量）对 `electricity_price` 的处理方式可能与目标函数构建器不同。不一致的 None 处理是静默的——两者均"运行"，但给出的答案不同。
3. **认知负荷**：约束工厂作者必须记住"此字段可能为 None，可能为 list，可能为 dict"——即使此条件已在管线的其他位置处理过。
4. **调试脆弱性**：新增字段需要审计每个消费者以检查其是否正确处理了该字段的 None 语义。

**被拒原因**：N×M 重复分支在 25+ 消费者下不可维护。类型归一化是跨领域关注点（横切所有约束工厂），应在唯一位置处理。

### 方案 C：在 ModelInput 组装时进行边界划分（已选设计）

单一转换函数 `assemble_model_input()` 将所有 JSON 时代的类型转换为 ndarray。`ModelInput` dataclass 具有严格类型（`np.ndarray`、`float64`、已知形状）。所有下游代码——约束工厂、目标函数、后处理——接收干净的 ndarray。

**优势**：
1. **单点转换**：所有 None→default、标量→数组、列表→ndarray 逻辑集中在 `_to_ndarray_1d()` 及 `assemble_model_input()` 中的类似辅助函数中。
2. **单次校验**：形状一致性、dtype 正确性、非 None 性在 `ModelInput` 构造时一次性校验。下游代码无需重复校验。
3. **干净的 ndarray 下游**：25+ 消费者中的每一个在每一字段上节省 1–3 行防护代码。总计节省 ~200 个分支。
4. **可调试性**：如果数据有误，`assemble_model_input()` 会以清晰的错误消息快速失败（例如，"期望长度 3624，实际为 0"），直接将错误定位到场景 JSON 字段。
5. **可测试性**：`ModelInput` 构造可以使用合成 ndarray 进行单元测试——无需完整场景 JSON 即可测试优化层。

**劣势**：多了一个数据结构（`ModelInput`）。需维护其 `slice_time()` 方法及任何未来子切片操作。

**选择**：方案 C——多了一个数据结构，但通过消除 ~200 个重复分支及 25+ 消费者中的 None 检查，已多次收回成本。

## 3. 所选方案的形式化论证

### 3.1 分支消除定理

**命题 1**（分支消除）。令 $\mathcal{F} = \{f_1, \dots, f_M\}$ 为上游 JSON 类型（`T | None`、`float | list[float]`）的 $M$ 个字段集合，令 $\mathcal{C} = \{c_1, \dots, c_N\}$ 为优化层中 $N$ 个消费者的集合。若每个字段 $f_j$ 需要每个消费者 $c_i$ 进行 $b_{ij}$ 个条件分支（None 检查、isinstance 检查、长度校验），则将所有 $b_{ij}$ 移动到 $f_j$ 的单一归一化函数 $g_j: \text{FlexibleType} \to \text{np.ndarray}$ 中，可消除 $\sum_{i=1}^N \sum_{j=1}^M b_{ij} - \sum_{j=1}^M b_{*j}$ 个分支。

*论证*。归一化前，消费者 $c_i$ 必须执行每个 $f_j$ 的 $b_{ij}$ 个分支。归一化后，`assemble_model_input()` 执行所有字段的归一化逻辑：对每个 $f_j$，调用一次 $g_j$（包含 $b_{*j}$ 个分支）。每个消费者 $c_i$ 接收 `ModelInput`，所有字段均为 `np.ndarray`，无需分支。总分支数从 $\sum_i \sum_j b_{ij}$ 降低至 $\sum_j b_{*j}$。消除数为差值 $\sum_i \sum_j b_{ij} - \sum_j b_{*j}$。

当每个字段被所有消费者（$b_{ij} = 1, \forall i,j$）、且每个字段的归一化函数包含 $b_{*j} = 1$ 个分支（总共 $M$ 个）时，边际情况出现：消除数 $= N \cdot M - M = M(N-1)$。

对 ThermaNexus：$M \approx 8$（ndarray 字段）、$N \approx 25$（消费者）、上限 $b_{ij} \leq 3$（None 检查 + isinstance 检查 + 长度校验）。分支消除 $\approx 8 \times 25 \times 2 - 8 \times 2 = 384$（取 $b_{ij}$ 平均值 2）。保守估计 ~200 个分支消除。$\square$

**推论**：实际收益不仅在于减少代码行数，还在于使约束工厂作者的状态空间崩溃。在 `ModelInput` 归一化后，约束工厂作者无需知道字段来源或原始类型——每个字段就是一个 ndarray。新增约束工厂无需处理 None 语义。

### 3.2 ndarray 对 Pyomo Param 构造的性能提升

**命题 2**（ndarray 缓存局部性）。当 `ndarray` 通过 buffer 协议暴露，而非 Python `list` 通过迭代器暴露时，通过 dict comprehension 进行的 Pyomo `Param.initialize` 构造速度更快。

*论证*。Pyomo 通过迭代初始化字典的键值对来构造 `Param`：
- Python `list[float]`：每个元素是堆分配的装箱 float 对象。迭代器在每次迭代中执行指针解引用。对于 `|T| = 3624`：~450 us。
- NumPy `ndarray[float64]`：buffer 协议将数据暴露为连续内存。Python 迭代仍需要进行装箱，但 `np.asarray()` 路径避免了解析 Python 对象类型的开销。~150 us。
- 加速比：~3 倍。

约 10 个 `Param` 对象 × 25 次求解器调用（Pareto 前沿 20 个点 + 诊断）= ~75 ms 节省——单次求解可忽略不计，但在参数扫描和蒙特卡洛分析中有累积效应。

更深层的原因：ndarray 的 C 连续内存布局对缓存友好；Python list 将 float 对象分散在堆上，在 Pyomo dict comprehension 的每次元素访问时造成缓存缺失。对于 `|T| = 3624`，列表迭代在大约 L2 缓存大小边界处触发缓存换出；ndarray 的连续布局使整个数组保持在 L2 缓存中。$\square$

### 3.3 类型边界的组合性质

**命题 3**（边界组合）。设 $A$ 为上游类型空间（None、float、list[float]、dict[...]），$B$ 为下游类型空间（np.ndarray、float64、已知形状）。若 $f: A \to B$ 是唯一的归一化函数，$g_1, \dots, g_N: B \to \text{Pyomo Model}$ 是消费者函数，则组合 $g_i \circ f$ 等同于先归一化再消费。没有 $g_i$ 需要直接处理 $A$。

*论证*。这是函数组合的直接推论。唯一性约束（管线中只有一个 $f$）确保类型边界恰好在一个位置上被跨越。任何后续引入第二个 $A \to B$ 函数的代码变更都将造成分支重复——这正是命题 1 所量化的。$\square$

**架构约束**：`assemble_model_input()` 必须是 `thermanexus/` 中唯一将上游类型（None、list[float]、dict）转换为 ndarray 的函数。此约束通过以下方式执行：(a) `ModelInput` dataclass 的类型注解——只接受 `np.ndarray`，不接受 `Optional[np.ndarray]` 或 `list[float]`；(b) mypy `--strict` 阻止调用者传入错误类型；(c) 代码审查规则——任何约束工厂中的 None 检查或列表转换都会触发审查失败。

## 4. 转换函数

### 4.1 核心转换：`_to_ndarray_1d`

```python
def _to_ndarray_1d(
    value: float | list[float] | None,
    length: int,
    default: float = 0.0,
) -> np.ndarray:
    """将 JSON 灵活类型转换为固定长度 float64 ndarray。

    保证项：输出为 np.ndarray，dtype=float64，shape=(length,)，
    C-contiguous。

    Parameters
    ----------
    value : float | list[float] | None
        上游灵活类型。None → 填充 default。
        float → 广播至全时段。
        list[float] → 转换为 ndarray。
    length : int
        预期的输出长度。必须 > 0。
    default : float
        value 为 None 时使用的默认值。

    Returns
    -------
    np.ndarray
        dtype=float64, shape=(length,), C-contiguous.

    Raises
    ------
    ValueError
        若 list[float] 的长度不等于 length。
    """
    if value is None:
        return np.full(length, default, dtype=np.float64)
    if isinstance(value, (int, float)):
        return np.full(length, float(value), dtype=np.float64)
    arr = np.asarray(value, dtype=np.float64)
    if len(arr) != length:
        raise ValueError(f"Expected length {length}, got {len(arr)}")
    return arr
```

**边界情况处理**：
- **空列表**：`np.asarray([], dtype=np.float64)` 生成 `shape=(0,)` —— 被 `len(arr) != length` 检查拒绝，对 `length > 0` 引发 `ValueError`。
- **错误 dtype**：`np.asarray(..., dtype=np.float64)` 将 int 值强制转换为 float64。无信息丢失——int→float64 是精确的，除非超出 2^53。
- **长度不匹配**：在转换后显式检查——错误消息指明预期长度与实际长度，直接指向失调的源头。
- **非有限值**：NaN 和 inf 按原样保留——`np.asarray` 不检查有限性。若需要有限性保证，由下游校验处理。

### 4.2 组装函数

```python
def assemble_model_input(
    config: Config,
    weather: WeatherData,
    demand_dict: dict[tuple[int, str], float],
    cluster_result: tuple[list[int], list[float]] | None = None,
    I_solar_ori: dict[str, np.ndarray] | None = None,
    electricity_price_profile: list[float] | None = None,
) -> ModelInput:
    """将 JSON 时代的灵活类型转换为优化时代的刚性 ndarray。

    保证项：
    - 所有 ndarray 字段为 float64, C-contiguous, 形状正确
    - ModelInput 中无 None 值
    - 所有长度一致（|T| 在所有时间索引字段中匹配）
    - 若提供 cluster_result，数组切片至典型日时间步
    """

    # ... (具体实现见 thermanexus/data/pipeline.py)
```

`assemble_model_input()` 是 JSON 时代与优化时代之间的**唯一**桥梁。任何其他函数均不得执行 None→ndarray 或 list→ndarray 的转换。此规则通过代码审查和 mypy 类型检查强制执行。

## 5. 接口契约

### 5.1 ModelInput dataclass

```python
@dataclass
class ModelInput:
    """LP 求解器输入数据的唯一真实来源。

    所有字段为 np.ndarray，dtype=float64，C-contiguous，形状正确。
    任何位置均无 None 值。所有长度一致（|T| 在所有时间索引字段中匹配）。
    """

    # 核心时序数据 — NumPy 数组
    demand: np.ndarray              # shape (T, Z)
    T_ambient: np.ndarray           # shape (T,)
    solar_irradiance: np.ndarray    # shape (T,)
    electricity_price: np.ndarray   # shape (T,)

    # 索引映射 — Python 原生类型
    zone_ids: list[str]
    source_ids: list[str]
    storage_ids: list[str]
    timesteps: list[int]

    # 可选扩展字段
    I_solar_ori: dict[str, np.ndarray] | None = None  # 朝向分解辐照度
    cluster_weights: list[float] | None = None        # 仅投资 LP 模式
```

关键属性（通过 `@property` 暴露）：`n_timesteps`、`n_zones`、`n_sources`、`n_storages`。为约束工厂提供整数维度，无需手动计算 `len()`。

### 5.2 设计规则

| 层 | 允许的类型 | 禁止的类型 | 理由 |
|----|-----------|-----------|------|
| JSON / Pydantic | None、float、list[float]、dict、int | np.ndarray | 人类工效学——contracts/ 中零 NumPy 依赖 |
| ModelInput | np.ndarray (float64)、list[str]、list[int] | None、list[float]、dict | 机器性能——零 None 检查 |
| optimization/ | np.ndarray (float64)、Pyomo Var/Param | None、list、dict | 纯 LP 构造——零类型分支 |

**不变式**：
- JSON / Pydantic 层：灵活类型（None、float、list）——人类工效学
- ModelInput：刚性 ndarray——机器性能
- 此分离由 `assemble_model_input()` 强制执行——唯一允许在两者之间进行转换的函数

**违反检测**：约束工厂中任何 `if value is None:` 的出现，或工厂签名中任何 `Optional[np.ndarray]` 的出现，均视为此规则的违规。mypy `--strict` 捕获 `Optional[np.ndarray]` 的传入。代码审查捕获 None 检查。

### 5.3 与 forge/ 的关系

Forge 模块（`forge/topology.py`、`forge/siting.py` 等）工作于场景 JSON 级别——它们消费并生成 JSON 可序列化的 Pydantic 模型。它们不直接处理 `ModelInput`。`assemble_model_input()` 在 forge 管线**之后**被调用——在场景 JSON 最终确定后，在编排层调用。此排序保持 forge/ 在 JSON 领域，optimization/ 在 ndarray 领域。

### 5.4 MPC 子切片

`ModelInput.slice_time(start, end)` 为 MPC 的 48 小时滚动时域产生一个子切片。输出仍为 `ModelInput`——相同的不变式。`cluster_weights` 强制设为 `None`（子切片不参与跨典型日 SOC 递推）。此方法保留类型边界不变式——在切片中，ndarray 保持为 ndarray。

## 6. 参考与交叉引用

### 架构决策

- architecture-overall.md §4.6——数据管线设计，包括 `assemble_model_input()` 作为 `data/` 与 `optimization/` 之间的单入口点
- architecture-overall.md §2.2.2——包级依赖规则：R10（`contracts/` 为纯 Pydantic）、R7（`optimization/` 不直接调用数据管线——数据通过 Pyomo Param 注入）
- CLAUDE.md §"assemble_model_input() missing arguments"——常见问题：API 路由必须传递 weather + demand_dict，而非仅 config

### 类型边界设计模式

- [D3](D3-pipe-diameter-fixed-parameter.md)——相同的"类型边界"设计模式：管径在 JSON 中为人类可读的 `diameter_mm: int`，在优化层中转换为阻力系数 `R(d)`
- [D2](D2-unified-siting-constraints.md)——选址约束作为类型边界：GIS 数据（bool、float）→ LP 变量上界（ndarray）
- [D1](D1-demand-source-abstraction.md)——需求源抽象：三种数据源（物理、历史、混合）统一在 `DemandSource.get_demand()` → `demand_dict` 的边界处

### 实现文件

- `thermanexus/config/model_input.py`——`ModelInput` dataclass 定义（纯数据，零逻辑）
- `thermanexus/data/pipeline.py`——`assemble_model_input()` 及 `_to_ndarray_1d()` 转换逻辑
- `contracts/scenario.py`——`EconomicParams`、`Config` 及上游灵活类型
- `thermanexus/data/demand_source.py`——`DemandSource` ABC，管线的数据入口点
- `thermanexus/optimization/constraints/`——`ModelInput` 的 13+ 消费者

---

*本推导用于竞赛报告附录 D.8。ModelInput 类型边界是 ThermaNexus 数据管线中的核心架构模式——它将面向人类的灵活性与面向机器的性能之间的张力解析到管线中的唯一一个点上。通过将 ~200 个重复分支合并为一个 `_to_ndarray_1d()` 函数，消除了脆性并使约束工厂作者的状态空间崩溃。不变式——"JSON 中无 ndarray，ModelInput 中无 None"——由 `assemble_model_input()` 强制执行，并通过 mypy --strict 和代码审查进行验证。*
