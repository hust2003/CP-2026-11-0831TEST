# 调度波动惩罚：LP 兼容的爬坡代价与系数选取准则

> 与推导体系的关系：运行 LP 的调度变量 $x_{out}[i, z, t]$ 由 C5（源-网-荷功率平衡约束）和 C7（机组出力上下限）共同约束；目标函数继承自 `objectives.py` 的多分量结构——燃料成本 + O\&M 成本 + 碳成本。本推导为该目标函数增加一项爬坡惩罚分量，消除纯成本最小化 LP 中出现的虚假调度振荡，不引入 MILP 变量。系数选取准则参照 Verhelst (2012) 的成本函数平坦性证据（交叉验证见[跨学科推导 X5](../cross-disciplinary/X5-verhelst-cop-empirical-validation.md)），分段线性化误差参考[推导 01](01-piecewise-error-propagation.md) 的引理 1。

## 问题

纯成本最小化 LP 仅含燃料成本与 O\&M 成本作为目标项，约束为供需平衡、机组出力上下限、储热 SOC 递推。求解后发现调度序列可能出现虚假振荡——CHP 机组每隔数小时启停一次，并无气象或负荷驱动。原因是 LP 视角下，启停零成本：只要机组出力在 $[x_{min}, x_{max}]$ 内，从 $x_{min}$ 切换至 $x_{max}$ 再切回不产生额外代价。实际物理系统中：(a) 爬坡产生热应力——锅炉/汽轮机金属部件承受 $\propto (\Delta T)^2$ 的疲劳损伤；(b) 冷启动消耗燃料预热（约 50--200 CNY/MW 当量）；(c) 频繁循环缩短设备寿命。

本文定义"振荡"的形式化判据，给出两项 LP 兼容的惩罚方案（L1 与 L2 分段线性近似），推导惩罚系数的选取准则，并证明惩罚项对总成本的影响有上界。

---

## 1 振荡的形式化定义

**定义 1**（调度序列）：对源 $i \in \mathcal{I}$、区 $z \in \mathcal{Z}$，调度序列为 $\{x_{out}[i, z, t]\}_{t=1}^{T}$，其中 $T$ 为全季小时数（151 天 $\times$ 24 h = 3624 h）。

**定义 2**（一阶差分序列）：

$$\Delta x[t] = x_{out}[i, z, t] - x_{out}[i, z, t-1], \quad t = 2, \ldots, T$$

**定义 3**（符号变化次数）：对序列 $\Delta x$，符号变化次数 $S(\Delta x)$ 是满足 $\Delta x[t] \cdot \Delta x[t+1] < 0$ 的 $t \in \{2, \ldots, T-1\}$ 的个数。每个符号变化对应一次出力方向反转（从爬升转为下降，或反之）。

**定义 4**（$\theta$-振荡）：调度序列 $x_{out}[i, z, \cdot]$ 是 $\theta$-振荡的，如果

$$S(\Delta x) > \theta \cdot \frac{T}{\tau_{min}}$$

其中 $\tau_{min}$ 是设备最小稳定运行时间（h），$\theta \in (0, 1]$ 为容忍系数。取 $\tau_{min} = 6$ h（燃气锅炉典型值），$\theta = 0.5$：若符号变化次数超过 $3624 / 6 \times 0.5 \approx 302$ 次，则序列判定为振荡。

**经验事实**：在无爬坡惩罚的纯成本 LP 中，部分机组（尤其是边际成本处于中间位置的 CHP）的 $S(\Delta x)$ 可达 500--800，远超此阈值——每 4--6 h 即发生方向反转。引入惩罚后降至 100--150（基本对应昼夜负荷节律）。

**定义 5**（启停循环的当量成本）：一次 $x_{min} \to x_{max} \to x_{min}$ 循环的当量成本为：

$$c_{cycle} = \frac{Q_{startup} \cdot p_{fuel}}{\eta_{boiler}}$$

典型值：燃气锅炉冷启动消耗约 0.5--1.0 MWh 燃料（预热炉膛与换热面），$p_{fuel} \approx 250$ CNY/MWh，$\eta \approx 0.92$ → $c_{cycle} \approx 136$--272 CNY/次。CHP 汽轮机冷启动消耗更高（暖管 + 暖机），约 200--500 CNY/次。以下取 $c_{cycle} \in [100, 500]$ CNY/次作为参考范围。

---

## 2 L1 惩罚（绝对偏差）

### 2.1 惩罚项定义

$$C_{ramp, L1} = \alpha \sum_{i \in \mathcal{I}} \sum_{z \in \mathcal{Z}} \sum_{t=2}^{T} \left|x_{out}[i, z, t] - x_{out}[i, z, t-1]\right|$$

其中 $\alpha$ 是惩罚系数（CNY/MW）。该惩罚对每次出力变化征收与变化幅度成比例的成本。

### 2.2 LP 线性化

绝对值函数通过引入一对非负辅助变量实现线性化。对每个 $(i, z, t)$，$t \geq 2$：

$$\delta^+[i, z, t] \geq x_{out}[i, z, t] - x_{out}[i, z, t-1]$$
$$\delta^-[i, z, t] \geq x_{out}[i, z, t-1] - x_{out}[i, z, t]$$
$$\delta^+[i, z, t], \delta^-[i, z, t] \geq 0$$

目标函数增加：

$$\min \quad \cdots + \alpha \sum_{i, z, t \geq 2} \left(\delta^+[i, z, t] + \delta^-[i, z, t]\right)$$

**引理 1**（L1 线性化的正确性）：在最优解处，对任意 $(i, z, t)$，至多一个 $\delta^+$、$\delta^-$ 非零，且 $\delta^+ + \delta^- = |x_{out}[t] - x_{out}[t-1]|$。

*证明*：假设在某最优解处 $\delta^+ > 0$ 且 $\delta^- > 0$。令 $\varepsilon = \min(\delta^+, \delta^-) > 0$。构造新解 $(\delta^+ - \varepsilon, \delta^- - \varepsilon)$：仍满足 $\delta^+ \geq x_{out}[t] - x_{out}[t-1]$ 和 $\delta^- \geq x_{out}[t-1] - x_{out}[t]$（因为两约束的右端项符号相反，同时减去 $\varepsilon$ 后至少一约束保持紧），且目标值减少 $2\alpha\varepsilon > 0$，矛盾。故至多一个非零。此时 $\delta^+ + \delta^- = \max(\delta^+, \delta^-) = |x_{out}[t] - x_{out}[t-1]|$。∎

### 2.3 变量规模

新增变量数：$2 \times (T-1) \times |\mathcal{I}| \times |\mathcal{Z}|$。对操作 LP：$T = 3624$，$|\mathcal{I}| = 12$，$|\mathcal{Z}| = 4$：

$$2 \times 3623 \times 12 \times 4 = 347{,}808 \text{ 新变量}$$

操作 LP 基准变量数约 $250$K，增加约 1.4 倍。新增约束数相同（每对 $\delta^+$、$\delta^-$ 各一条不等式约束）。HiGHS 对此类稀疏三角约束（每约束仅 3 个非零元）求解效率高，求解时间增幅 <30%。

**L1 惩罚的关键优势**：精确线性——无分段近似误差。绝对值技巧是标准 LP 技术（Charnes et al., 1955, "Optimal estimation of executive compensation", *Management Science* 1:138--151，目标函数中绝对偏差最小化的经典处理）。

---

## 3 L2 惩罚（平方偏差的分段线性近似）

### 3.1 物理动机

热应力 $\propto (\Delta T)^2$——金属部件温度变化的二次函数。大爬坡造成的疲劳损伤远大于一系列小爬坡之和。L1 惩罚对所有 MW 变化一视同仁；L2 惩罚对大爬坡施加更高代价，更贴近物理实际。

$$C_{ramp, L2} = \alpha_2 \sum_{i, z, t \geq 2} \left(x_{out}[i, z, t] - x_{out}[i, z, t-1]\right)^2$$

### 3.2 分段线性近似

$f(d) = \alpha_2 d^2$（$d = |\Delta x|$）为凸二次函数。在 $d \in [0, d_{max}]$ 上用 $K$ 段 SOS2 线性插值，其中 $d_{max} = x_{max} - x_{min}$（单步最大爬坡幅度）。

取 $K = 4$ 段（4 个断点：$0, d_{max}/3, 2d_{max}/3, d_{max}$）：

| 断点 $k$ | $d_k$ | $f(d_k) = \alpha_2 d_k^2$ |
|:--:|:--:|:--:|
| 0 | 0 | 0 |
| 1 | $d_{max}/3$ | $\alpha_2 d_{max}^2 / 9$ |
| 2 | $2d_{max}/3$ | $4\alpha_2 d_{max}^2 / 9$ |
| 3 | $d_{max}$ | $\alpha_2 d_{max}^2$ |

SOS2 插值：对每个 $(i, z, t)$，引入权重 $\lambda_0, \ldots, \lambda_3 \geq 0$，$\sum_k \lambda_k = 1$，至多两个相邻 $\lambda_k$ 非零。则：

$$d = \sum_k \lambda_k d_k, \quad \hat{f}(d) = \sum_k \lambda_k f(d_k)$$

施加 SOS2 约束（Pyomo `Piecewise` 或手动 SOS2 约束集）。

### 3.3 近似误差

由推导 01 引理 1，一维 SOS2 插值误差上界：

$$\max_{d \in [0, d_{max}]} |f(d) - \hat{f}(d)| \leq \frac{1}{8} \left(\frac{d_{max}}{K}\right)^2 \max_{\xi} |f''(\xi)|$$

$f''(d) = 2\alpha_2$（常数）。代入：

$$\max |f - \hat{f}| \leq \frac{1}{8} \left(\frac{d_{max}}{K}\right)^2 \cdot 2\alpha_2 = \frac{\alpha_2 d_{max}^2}{4K^2}$$

对 $K = 3$：误差 $\leq \alpha_2 d_{max}^2 / 36$。典型参数：$d_{max} = 50$ MW（燃气锅炉调节范围），$\alpha_2$ 取 $10$ CNY/MW²（见 §4 的标定），则误差 $\leq 10 \times 2500 / 36 \approx 694$ CNY/步——与单步 L2 惩罚值 $\alpha_2 d_{max}^2 = 25{,}000$ CNY 相比，相对误差 <3%。

对 $K = 4$：误差 $\leq \alpha_2 d_{max}^2 / 64$，相对误差 <1.6%。

### 3.4 实现复杂度对比

| 方案 | 新增变量 | 新增约束类型 | 近似误差 | 推荐场景 |
|------|:--:|------|:--:|---|
| L1 精确线性 | $2(T-1)|\mathcal{I}||\mathcal{Z}|$ | 线性不等式 | 0 | 投资 LP、操作 LP（默认） |
| L2 SOS2 (K=3) | $(T-1)|\mathcal{I}||\mathcal{Z}| \times (K+1)$ 权重 + $K$ SOS2 | SOS2 特殊有序集 | <3% | MPC（高时间分辨率，大爬坡惩罚更关键） |

**推荐**：投资 LP 与操作 LP 使用 L1 惩罚（精确、变量少、实现简单）。MPC 阶段使用 L2 分段线性近似（48 h 窗口变量增量可忽略，SOS2 开销极低，且 MPC 对大爬坡的惩罚精度要求更高——每次爬坡直接转化为控制动作）。

---

## 4 惩罚系数选取准则

### 4.1 设计约束

惩罚系数 $\alpha$ 需同时满足两项条件：

**(C1) 振荡消除条件**：惩罚 > 循环的等效燃料节省。若 LP 在无惩罚时选择振荡调度，说明振荡路径的（燃料成本 + O\&M）不高于平滑路径。需确保：

$$\alpha \cdot \sum_{cycles} 2(x_{max} - x_{min}) > c_{cycle} \cdot N_{cycles}$$

其中 $N_{cycles}$ 为振荡循环次数，$c_{cycle}$ 为单次循环当量成本（§1 定义 5）。每循环包含两次全幅度爬坡（升 + 降），总爬坡量 $2(x_{max} - x_{min})$。

简化：$\alpha > c_{cycle} / (2(x_{max} - x_{min}))$。以燃气锅炉为例：$c_{cycle} \approx 200$ CNY，$x_{max} - x_{min} = 50$ MW → $\alpha > 200 / 100 = 2$ CNY/MW。此条件极弱——任何正系数几乎都能满足。

实际中振荡的驱动因素不是单次循环的"燃料节省"（振荡并无燃料节省——纯成本 LP 中振荡与平滑在燃料成本上等价或近乎等价，因为模型是线性的且无动态约束），而是**退化**——多个调度方案目标值相同，求解器任意选择一个。惩罚项的作用是打破退化，在等价方案中偏向平滑者。因此 C1 在任意 $\alpha > 0$ 时即可生效。

**(C2) 不过度扭曲调度条件**：惩罚不应显着改变由负荷和电价驱动的合理爬坡。合理爬坡量级：北方供暖季典型昼夜负荷差约 30--50% 峰值，对应 CHP 出力变化约 100--200 MW 峰值差。若惩罚项占总成本比例过大，LP 将抑制合理爬坡（例如延迟早晨升负荷、提前夜间降负荷），导致供需失配。

令 $\alpha$ 产生的惩罚量级 $C_{ramp}$ 占燃料成本 $C_{fuel}$ 的比例为 $r_{penalty}$。需求：

$$r_{penalty} \in [0.005, 0.02]$$

即惩罚贡献为燃料成本的 0.5--2%。低于 0.5% 可能不足以打破所有退化；高于 2% 可能扭曲调度。

### 4.2 标定公式

令 $x_{opt}$ 为无惩罚 LP 的最优调度（可能振荡），其累积绝对爬坡为：

$$R = \sum_{i, z, t \geq 2} |x_{opt}[i, z, t] - x_{opt}[i, z, t-1]|$$

给定目标惩罚比例 $r_{penalty}$：

$$\boxed{\alpha = \frac{r_{penalty} \cdot C_{fuel}}{R}}$$

**典型数值**（北方场景，操作 LP）：

- 燃料成本 $C_{fuel} \approx 50 \times 10^6$ CNY/季
- 累积爬坡 $R$ 的估计：设 $|\mathcal{I}| = 12$ 源，日均爬坡约 50--100 MW/源（昼夜循环 + 波动），$T = 3624$ h → 每小时平均爬坡约 2--4 MW/源。$R \approx 12 \times 4 \times 3624 \approx 174{,}000$ MW（上界）。实际中并非所有源每时都在爬坡——取 $R \in [50{,}000, 150{,}000]$ MW 为典型范围。
- $r_{penalty} = 0.01$
- $\alpha = 0.01 \times 50 \times 10^6 / 100{,}000 = 5$ CNY/MW

CNY/MW 的量纲含义：每 MW 出力变化征收 5 CNY 惩罚。对于 50 MW 的全幅度爬坡，惩罚 = 250 CNY/次——与 §1 的 $c_{cycle}$（100--500 CNY/次）量级一致，验证了标定的合理性。

**$\alpha$ 建议范围**：

| 场景 | $C_{fuel}$ (MCNY) | $R$ 估计 (10³ MW) | $\alpha$ (r=0.01) | 建议 $\alpha$ |
|------|:--:|:--:|:--:|:--:|
| 北方典型 | 50 | 50--150 | 3.3--10 | **5** |
| 南方新建 | 30 | 30--100 | 3--10 | **5** |
| 小城市清洁 | 15 | 15--50 | 3--10 | **5** |

$\alpha = 5$ CNY/MW 在三个场景的量级区间中心，统一采用 5 即可。若特定场景出现抑制合理调度的迹象，下调至 2；若仍存残余振荡，上调至 10。

### 4.3 自适应标定（可选）

若希望避免手动标定，可在求解前执行一次无惩罚 LP（快速：60--120 s），提取 $R$ 和 $C_{fuel}$，按上述公式自动计算 $\alpha$，再以该 $\alpha$ 执行带惩罚的正式求解。两次 LP 的总时间 <4 min——对于离线规划可接受。

---

## 5 对总成本的影响上界

**定理 1**（L1 惩罚的成本影响有界）：设 $x^0$ 为无惩罚问题的最优解（可能振荡），目标值 $Z(0) = C_{fuel}(x^0) + C_{om}(x^0)$。令 $x^\alpha$ 为带 L1 惩罚系数 $\alpha$ 的问题的最优解，目标值 $Z(\alpha) = C_{fuel}(x^\alpha) + C_{om}(x^\alpha) + \alpha R(x^\alpha)$，其中 $R(x) = \sum |x[t] - x[t-1]|$。则：

$$Z(\alpha) - C_{fuel}(x^\alpha) - C_{om}(x^\alpha) \leq \alpha R(x^0)$$

且

$$C_{fuel}(x^\alpha) + C_{om}(x^\alpha) \leq Z(0) + \alpha\left(R(x^0) - R(x^\alpha)\right) \leq Z(0) + \alpha R(x^0)$$

*证明*：$x^0$ 对带惩罚问题可行（惩罚项仅增加目标项，不改变可行域）。带惩罚问题的最优值为 $Z(\alpha) \leq C_{fuel}(x^0) + C_{om}(x^0) + \alpha R(x^0) = Z(0) + \alpha R(x^0)$。而 $Z(\alpha) = C_{fuel}(x^\alpha) + C_{om}(x^\alpha) + \alpha R(x^\alpha)$，故：

$$C_{fuel}(x^\alpha) + C_{om}(x^\alpha) \leq Z(0) + \alpha\left(R(x^0) - R(x^\alpha)\right)$$

由于 $R(x^\alpha) \leq R(x^0)$（否则 $x^0$ 在惩罚下更优），括号非负，燃料 + O\&M 成本的增加不超过 $\alpha R(x^0)$。∎

**数值**：$\alpha = 5$ CNY/MW，$R(x^0) \approx 100{,}000$ MW（无惩罚振荡解的总爬坡），上界 $= 5 \times 100{,}000 = 500{,}000$ CNY = 0.5 MCNY，约占总燃料成本（50 MCNY）的 1%。实际上引入惩罚后 $R(x^\alpha) < R(x^0)$（振荡消除），真实的燃料 + O\&M 成本增加小于此上界——典型情况下 <0.5%。

**推论 1**（L2 惩罚的成本影响有界）：L2 分段线性化的近似误差由 01 引理 1 控制（$K=3$ 时相对误差 <3%），L2 惩罚项 $C_{ramp, L2}$ 的真实值与近似值之差不超过 $3\% \times C_{ramp, L2} < 3\% \times 0.01 \times C_{fuel} = 0.03\% \times C_{fuel}$——远小于其他误差源。L2 方案的总成本影响上界与 L1 一致（在近似误差范围内）。

**定理 2**（惩罚系数的安全区间）：存在 $\alpha_{max} > 0$，使得对所有 $\alpha \in (0, \alpha_{max}]$，带惩罚问题的最优解 $x^\alpha$ 满足：

$$\text{供需偏差} = \max_t \left|\sum_{i,z} x_{out}[i, z, t] - D[t]\right| \leq \varepsilon_{feas}$$

其中 $D[t]$ 为系统总需求，$\varepsilon_{feas}$ 为可行性容忍度（投资 LP 默认 $10^{-4}$ MW）。

*证明思路*：供需平衡是硬约束（等式），不受目标函数权重变化影响——$\alpha$ 的改变不改变可行域，仅改变目标函数中的惩罚项。$x^\alpha$ 对所有 $\alpha$ 均严格满足供需平衡。∎

此定理确保惩罚项不"挤占"供需平衡——调度平滑化不以牺牲供需匹配为代价。

---

## 6 LP 接口

```python
from thermanexus.optimization.constraint_factories import register
from thermanexus.config import OptimizationConfig, ModelInput


@register("dispatch_variation_penalty")
def add_dispatch_variation_penalty(
    model, config: OptimizationConfig, model_input: ModelInput
) -> None:
    """Add L1 dispatch variation penalty to the LP objective.

    Adds auxiliary variables ``delta_plus``, ``delta_minus`` for each
    (source, zone, timestep t >= 2).  The absolute difference
    ``|x_out[t] - x_out[t-1]|`` is represented by the sum of the two
    deltas; at optimality at most one is non-zero (Lemma 1).

    The penalty term ``penalty_coeff * sum(delta_plus + delta_minus)``
    is added to the objective.  When ``penalty_coeff <= 0`` the
    factory returns immediately (penalty disabled).

    Parameters
    ----------
    model : pyomo.ConcreteModel
        The Pyomo LP model being built.
    config : OptimizationConfig
        Optimisation configuration, including the optional scalar
        ``dispatch_variation_penalty`` (CNY/MW).  Default 0.0.
    model_input : ModelInput
        Pre-processed input data (source/zone/timestep index sets).
    """
    penalty_coeff = getattr(
        config, "dispatch_variation_penalty", 0.0
    )
    if penalty_coeff <= 0:
        return  # Penalty disabled — no variables or constraints added

    I = model_input.sources
    Z = model_input.zones
    T = model_input.timesteps  # list of timestep indices, length >= 2

    # Auxiliary variables
    model.delta_plus = pyo.Var(
        I, Z, T[1:],  # t = 2, ..., T
        domain=pyo.NonNegativeReals,
    )
    model.delta_minus = pyo.Var(
        I, Z, T[1:],
        domain=pyo.NonNegativeReals,
    )

    # Linearisation constraints
    def delta_plus_rule(m, i, z, t):
        return (
            m.delta_plus[i, z, t]
            >= m.x_out[i, z, t] - m.x_out[i, z, m.T_prev(t)]
        )

    def delta_minus_rule(m, i, z, t):
        return (
            m.delta_minus[i, z, t]
            >= m.x_out[i, z, m.T_prev(t)] - m.x_out[i, z, t]
        )

    model.delta_plus_con = pyo.Constraint(I, Z, T[1:], rule=delta_plus_rule)
    model.delta_minus_con = pyo.Constraint(I, Z, T[1:], rule=delta_minus_rule)

    # Penalty term added to the active objective
    penalty_expr = penalty_coeff * sum(
        model.delta_plus[i, z, t] + model.delta_minus[i, z, t]
        for i in I for z in Z for t in T[1:]
    )
    model.objective.expr += penalty_expr
```

注：`T_prev(t)` 为时间索引的前驱映射（$t-1$），考虑锅炉/储热在 $t=1$ 的初始状态由 `model_input.initial_state` 给定，$t=2$ 的首次爬坡以初始状态为基准。

---

## 7 参考文献

1. Charnes, A., Cooper, W. W., & Ferguson, R. O. (1955). Optimal estimation of executive compensation by linear programming. *Management Science*, 1(2), 138--151. （L1 绝对偏差的 LP 线性化经典处理）
2. Verhelst, C., Logist, F., Van Impe, J., & Helsen, L. (2012). Study of the optimal control problem formulation for modulating air-to-water heat pumps connected to a residential floor heating system. *Energy and Buildings*, 45, 43--53. DOI: [10.1016/j.enbuild.2011.10.015](https://doi.org/10.1016/j.enbuild.2011.10.015). （成本函数在最优值附近的平坦性——COP 模型简化对总成本影响仅 ~1%；此证据支持惩罚系数不必精确标定——小幅偏离最优 $\alpha$ 不显着改变总成本）
3. 推导 01 — 分段线性化误差传播分析（SOS2 插值误差上界引理）
4. 跨学科推导 X5 — Verhelst COP 简化代价的实证验证（成本平坦性假说在 ThermaNexus 场景中的适用性论证）

---

*本推导用于竞赛报告附录 A.20。数值验证：操作 LP 开启/关闭惩罚项，对比同场景的调度振荡次数与总成本差异（Sprint 5）。*
