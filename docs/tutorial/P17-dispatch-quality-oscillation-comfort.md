# P17. 调度品质：振荡惩罚与舒适度验证

> 面向全体队员 | 预估阅读时间：50 min | 前置知识：P1（线性规划基础）、P4（集中供热物理基础）、P7（模型预测控制入门）
>
> 合并两篇算法推导的知识：推导 20（调度波动惩罚——LP 兼容的爬坡代价与系数选取准则）与推导 32（舒适品质统计指标——约束裕度、温度波动与超调频次）。两者共同回答一个问题：纯成本最小化 LP 给出的调度方案是否在物理上合理、在舒适上合格。

---

## 1. 问题：为什么纯 LP 调度会振荡

### 1.1 一个令人不安的发现

投资 LP 和运行 LP 以最小化总成本（燃料 + O&M + 碳税 + 年化投资）为目标。求解后得到的调度序列 $x_{out}[i, z, t]$（热源 $i$ 在 zone $z$、时刻 $t$ 的出力）在代价函数视角下是"最优"的。但当我们将这个序列逐时画出时，经常看到这样的模式：CHP 机组每隔 3--6 小时从满负荷跳至零、再从零跳回满负荷，并无对应的气象或负荷驱动。

这种现象在集中供热优化文献中已有记载。Verhelst et al. (2012) 在研究空气源热泵与地板辐射供暖的最优控制问题时观察到：纯成本驱动 LP 调度产生的启停循环次数是规则式调度（rule-based scheduling）的 2--3 倍。其根源在于**成本函数的平坦性**——在最优解附近，多个调度方案的目标值几乎相同，LP 求解器在它们之间任意选择，而这些等价的解在"平滑度"上差异巨大。

### 1.2 振荡的形式化定义

为量化这一现象，推导 20 给出了$\theta$-振荡的判据。

**定义 1**（一阶差分序列）。对给定的源 $i$ 和 zone $z$，定义逐时出力变化的序列：

$$\Delta x[t] = x_{out}[i, z, t] - x_{out}[i, z, t-1], \quad t = 2, \ldots, T$$

其中 $T = 3624$ h（151 天采暖季 $\times$ 24 h）。

**定义 2**（符号变化次数）。$S(\Delta x)$ 是满足 $\Delta x[t] \cdot \Delta x[t+1] < 0$ 的 $t \in \{2, \ldots, T-1\}$ 的个数。每次符号变化对应一次出力方向反转（从爬升转为下降，或反之）。

**定义 3**（$\theta$-振荡）。调度序列是 $\theta$-振荡的，如果

$$S(\Delta x) > \theta \cdot \frac{T}{\tau_{min}}$$

其中 $\tau_{min}$ 是设备最小稳定运行时间（燃气锅炉典型值 $\tau_{min} = 6$ h），$\theta \in (0, 1]$ 为容忍系数。取 $\theta = 0.5$：若符号变化超过 $3624 / 6 \times 0.5 \approx 302$ 次，则序列判定为振荡。

在无爬坡惩罚的纯成本 LP 中，部分机组（尤其是边际成本处于中间位置的 CHP）的 $S(\Delta x)$ 可达 500--800，远超此阈值——平均每 4--6 h 即发生方向反转。引入惩罚后降至 100--150，基本对应昼夜负荷节律。

### 1.3 振荡为何是"物理病态"

从纯数学角度，出力在 $[x_{min}, x_{max}]$ 内任意切换并不违反任何约束——所有方案都满足供需平衡。但从物理角度，频繁爬坡产生三重代价：

1. **热应力疲劳**。锅炉/汽轮机金属部件承受的温度应力与 $(\Delta T)^2$ 成正比。大爬坡造成的疲劳损伤远大于一系列小爬坡之和。
2. **冷启动燃料消耗**。燃气锅炉冷启动消耗约 0.5--1.0 MWh 燃料用于预热炉膛与换热面，折算成本约 100--500 CNY/次（推导 20 定义 5）。
3. **设备寿命缩短**。频繁启停循环加速密封件老化、增加维护频次。

这些代价在纯 LP 目标函数中完全没有体现——因为 LP 只计入了燃料消耗、O&M 和碳税，未计入与出力变化速率相关的成本。因此，需要向目标函数增加一项与调度变化幅度成正比的惩罚，使 LP 在等价方案中偏好平滑者。

### 1.4 一个具体例子

考虑一台热泵在 3 小时内的调度。室外温度在 3 小时内稳定在 +10°C 附近，热泵 COP 分别为 3.5、3.4、3.5（微小波动由湿度变化引起）。纯成本 LP 看到：

- 第 1 小时：COP=3.5，成本最低 → HP=100 MW
- 第 2 小时：COP=3.4，略有上升 → HP=0 MW
- 第 3 小时：COP=3.5，恢复 → HP=100 MW

COP 差异仅 0.1，但调度差异是 100 MW——满负荷到零再回到满负荷。这在数学上是最优的（省了 2.9% 的电费），在物理上是不可能的——真实热泵无法在 1 小时内从 0 切换至 100 MW 再切回。

---

## 2. 调度变化惩罚项设计

### 2.1 核心思路：软惩罚而非硬约束

解决振荡的最直接方法是向目标函数添加一项与逐时出力变化幅度成正比的成本：

$$C_{ramp} = \alpha \sum_{i \in \mathcal{I}} \sum_{z \in \mathcal{Z}} \sum_{t=2}^{T} \left|x_{out}[i, z, t] - x_{out}[i, z, t-1]\right|$$

其中 $\alpha$ 是惩罚系数（CNY/MW）。注意这里使用的是**软惩罚**（soft penalty）而非硬约束——它与 C5（爬坡率硬约束 $|\Delta P| \leq r \cdot capacity$）并存，但角色不同：

| 机制 | 类型 | 作用 |
|------|------|------|
| C5 爬坡约束 | 硬约束 | 禁止物理上不可实现的爬坡（如热泵 10 min 内从 0 到 100 MW） |
| 调度变化惩罚 | 软成本 | 在 C5 允许的范围内进一步鼓励平滑——抑制不必要的频繁小幅度爬坡 |

二者共存：C5 提供硬上界（"不能做什么"），调度变化惩罚提供软引导（"尽量不做什么"）。

### 2.2 L1 范数的 LP 线性化

选用 L1 范数（绝对偏差）而非 L2（平方偏差）的关键理由是：L1 可以用一组线性不等式精确表示，不需要分段近似或 SOS2 特殊有序集。这是 LP 的标准技术，可追溯至 Charnes et al. (1955)。

对每个 $(i, z, t)$（$t \geq 2$），引入一对非负辅助变量：

$$\delta^+[i, z, t] \geq x_{out}[i, z, t] - x_{out}[i, z, t-1]$$
$$\delta^-[i, z, t] \geq x_{out}[i, z, t-1] - x_{out}[i, z, t]$$
$$\delta^+[i, z, t], \delta^-[i, z, t] \geq 0$$

目标函数增加：

$$\min \quad \cdots + \alpha \sum_{i, z, t \geq 2} \left(\delta^+[i, z, t] + \delta^-[i, z, t]\right)$$

**引理**（L1 线性化的正确性，见推导 20 引理 1）。在最优解处，对任意 $(i, z, t)$，至多一个 $\delta^+$、$\delta^-$ 非零，且 $\delta^+ + \delta^- = |x_{out}[t] - x_{out}[t-1]|$。

*直观证明*：假设在某最优解处 $\delta^+ > 0$ 且 $\delta^- > 0$。令 $\varepsilon = \min(\delta^+, \delta^-) > 0$，同时减去 $\varepsilon$。新解仍满足约束（因为两约束的右端项符号相反，同时减少 $\varepsilon$ 后至少一约束保持紧），但目标值减少 $2\alpha\varepsilon > 0$，与原最优矛盾。故至多一个非零，此时和等于绝对偏差。

对运行 LP（$T = 3624$，$|\mathcal{I}| = 12$，$|\mathcal{Z}| = 4$），新增约 $2 \times 3623 \times 12 \times 4 = 347,808$ 个变量和同等数量的稀疏三角约束。HiGHS 对此类约束求解效率高，求解时间增幅通常小于 30%。

### 2.3 L1 vs L2：何种场景用何种方案

L1 惩罚对所有 MW 变化一视同仁——从 10 MW 到 20 MW 和从 50 MW 到 60 MW 的代价相同。但热应力与 $(\Delta T)^2$ 成正比，大爬坡的疲劳损伤远大于小爬坡。因此，MPC 阶段（48 h 窗口，高时间分辨率，大爬坡惩罚更关键）推荐使用 L2 分段线性近似。

L2 惩罚：$f(d) = \alpha_2 d^2$，$d = |\Delta x|$。以 $K = 4$ 段 SOS2 分段线性插值近似，近似误差异步 < 1.6%（推导 20 §3.3）。SOS2 开销在 48 h 窗口可忽略。

| 方案 | 新增变量 | 近似误差 | 推荐场景 |
|------|:--:|:--:|---|
| L1 精确线性 | $2(T-1)|\mathcal{I}||\mathcal{Z}|$ | 0 | 投资 LP、运行 LP（默认） |
| L2 SOS2 (K=4) | $(T-1)|\mathcal{I}||\mathcal{Z}| \times 5$ | < 1.6% | MPC（48h，对大爬坡惩罚精度要求更高） |

### 2.4 惩罚系数 $\alpha$ 如何选取

$\alpha$ 的选取需要平衡两项互相矛盾的要求：

**（C1）振荡消除条件**。在纯成本 LP 中，振荡的驱动力不是"振荡方案比平滑方案便宜"（线性模型中两者成本近乎等价），而是**退化**（degeneracy）——求解器在多个等价方案中任意选一个。因此只要 $\alpha > 0$，惩罚项就打破退化，引导求解器选择平滑者。C1 在任意正 $\alpha$ 下自动满足。

**（C2）不过度扭曲调度条件**。$\alpha$ 过大将抑制由负荷和电价驱动的**合理爬坡**。例如，早晨气温回升导致的负荷降低应当触发 CHP 降出力——这是合理的调度响应，不应被惩罚压制。需求：惩罚贡献占总燃料成本的比例 $r_{penalty} \in [0.005, 0.02]$，即 0.5%--2%。

**标定公式**（推导 20 §4.2）：

$$\boxed{\alpha = \frac{r_{penalty} \cdot C_{fuel}}{R}}$$

其中 $R = \sum_{i, z, t \geq 2} |x_{opt}[i, z, t] - x_{opt}[i, z, t-1]|$ 为无惩罚 LP 解的累积绝对爬坡，$C_{fuel}$ 为燃料成本。

北方典型场景的数值：$C_{fuel} \approx 50 \times 10^6$ CNY/季，$R \in [50,000, 150,000]$ MW，$r_{penalty} = 0.01$，得 $\alpha \approx 3.3$--10 CNY/MW。统一取 $\alpha = 5$ CNY/MW 在三个预设场景的量级区间中心。若特定场景出现抑制合理调度的迹象，下调至 2；若仍有残余振荡，上调至 10。

**量纲验证**。$\alpha = 5$ CNY/MW 意味着 50 MW 的全幅度爬坡征收 250 CNY 惩罚——与 §1.3 的冷启动当量成本（100--500 CNY/次）量级一致，验证了标定的合理性。

### 2.5 惩罚对总成本的影响有上界

推导 20 定理 1 证明：带 L1 惩罚的最优解的燃料 + O&M 成本与无惩罚最优解的差值不超过 $\alpha R(x^0)$，其中 $R(x^0)$ 是无惩罚振荡解的累积爬坡。取 $\alpha = 5$，$R(x^0) \approx 100,000$ MW，上界 $= 5 \times 100,000 = 500,000$ CNY = 0.5 MCNY，约占总燃料成本（50 MCNY）的 1%。实际中引入惩罚后 $R(x^\alpha) < R(x^0)$（振荡消除），真实的成本增加通常 <0.5%。

定理 2 进一步证明：惩罚项不改变可行域——供需平衡是硬等式约束，不受目标函数权重影响。调度平滑化不以牺牲供需匹配为代价。

---

## 3. 舒适度不只是二值约束

### 3.1 问题：二元判据丢失了什么

C7 舒适约束强制 $T_{indoor} \in [18, 22]$ °C。作为硬约束，它保证了解可行——但"约束满足"不等于"舒适良好"。两组室内温度序列可以同时满足 C7，但质量迥异：

- **方案 A**：每时刻 $T_{indoor} = 20.0 \pm 0.2$ °C——稳定、舒适。
- **方案 B**：$T_{indoor}$ 在 18.1 °C 和 21.9 °C 之间以 3 小时周期震荡——始终在带内，但住户会感到明显的冷热交替。

二元判据将这两者标记为同等的"可行"——丢失了约束裕度和时序动态信息。推导 32 定义了三个统计指标，将"约束满足"翻译为可量化的舒适品质度量。

### 3.2 指标一：舒适裕度比（CHR）

**定义**（舒适裕度比，Comfort Headroom Ratio）。定义逐时裕度 $h_z[t] = T_{indoor, z}[t] - 18$ °C（距下界的距离）。以 $\theta_{buf} = 2$ °C 为缓冲阈值（即 $T_{indoor} \geq 20$ °C）：

$$\boxed{
\mathrm{CHR} = \frac{\left|\{(t, z): h_z[t] \geq \theta_{buf}\}\right|}{T \cdot |Z|}
}$$

CHR $\in [0, 1]$，目标 $\geq 0.85$——至少 85% 的 zone-时刻处于舒适区间。

$\theta_{buf} = 2$ °C 的选取依据：ISO 7730:2005 A 类热舒适允许的操作温度漂移为 $\pm 1.0$ K，1R1C 参数标定误差约 $\pm 0.5$ °C，TFT 逐时气象预报 MAPE 对应约 $\pm 1.0$ °C 的不确定性。取 2 °C 为保守缓冲，吸收这些误差。

**LP 解的典型 CHR 行为**。在成本最小化 LP 中，$T_{indoor}$ 仅通过 C7 的上下界与目标函数间接关联——目标函数不含室内温度的显式项。$T_{indoor}$ 由热平衡约束和 1R1C 瞬态递推确定，是供热量的结果而非决策变量。LP 无动机将室温压至 18 °C——压低室温意味着少供热，但少供热会导致下一时刻更大的供热需求。在稳态附近，$T_{indoor}$ 趋向于室外温度和供热功率平衡的自然值（通常 19--21 °C）。因此，LP 解的 CHR 通常为 0.90--0.95——仅极端寒潮日或热源容量接近饱和时，室温才被迫接近下界。

$h_z[t] \in [0, 2)$ °C 的临界小时指示了容量充足性问题——这些时刻的时空分布是系统薄弱环节的直接诊断。

### 3.3 指标二：温度波动满意度（FSR）

**定义**（温度波动标准差）。对 zone $z$：

$$\boxed{
\sigma_z = \sqrt{\frac{1}{T - 1} \sum_{t=1}^{T} \left(T_{indoor, z}[t] - \bar{T}_{indoor, z}\right)^2}
}$$

**定义**（波动满意度，Fluctuation Satisfaction Rate）：

$$\boxed{
\mathrm{FSR} = \frac{\left|\{z \in Z: \sigma_z < \sigma_{max}\}\right|}{|Z|}
}$$

其中 $\sigma_{max} = 0.5$ °C。目标 $\mathrm{FSR} = 1.0$——所有 zone 的逐时温度标准差均在 0.5 °C 以内。

$\sigma_{max}$ 的选取依据：ISO 7730:2005 A 类要求操作温度的循环幅度 $< 1.0$ K，其标准差（对正弦近似）约为幅度的 $1/\sqrt{2} \approx 0.71$ K。取 $\sigma_{max} = 0.5$ °C 留出安全裕度。

**为什么 $\sigma_z$ 通常很小**。建筑的一阶热惯性（1R1C，时间常数 $\tau = 50$--$200$ h）充当低通滤波器。即使 LP 的逐时供热调度有较大波动（如 §1.4 的热泵 0--100 MW 跳跃），传递到 $T_{indoor}$ 的波动已被 $\tau$ 显著衰减。取最轻原型 $\tau_{min} \approx 40$ h（居住轻型），极端驱动温差 $\Delta T_{driving} \approx 40$ K，逐时变化上限 $= 1/40 \times 40 = 1.0$ K。对典型冬季日温差变化（$\Delta T_{driving} \approx 10$ K），逐时变化 $\leq 0.25$ K。因此预期 $\sigma_z \approx 0.2$--$0.4$ °C。

若 $\mathrm{FSR} < 1.0$，需检查：(a) 是否存在调度振荡（此时 §2 的调度变化惩罚可抑制）；或 (b) zone 聚合中轻质与重质建筑混在同一 zone，导致轻质建筑主导波动。

### 3.4 指标三：超调与欠调频次（MPC 专用）

前两个指标（CHR 和 FSR）对开环 LP 解和 MPC 闭环仿真均适用。但**超调/欠调率仅对 MPC 场景具有诊断价值**——因为在投资 LP 和运行 LP 中，C7 为硬约束，$T_{indoor}$ 永不越界，这两个指标退化为零。

在 MPC 闭环中，控制器每周期使用 TFT 预报求解 48 h 有限时域 LP。预报误差使实际 $T_{indoor}$ 可能偏离约束区间：

- **P50 预报低估需求**：TFT 中位数预报约 50% 概率低估实际负荷 → 供热量不足 → $T_{indoor}$ 漂移至 18 °C 以下。
- **P50 预报高估需求** → 供热量过剩 → $T_{indoor}$ 超出 22 °C。

**定义**（超调率与欠调率）。以 $\varepsilon = 0.5$ °C 为测量容差：

$$\boxed{
r_{over} = \frac{\left|\{(t, z): T_{indoor, z}[t] > 22.5\}\right|}{T \cdot |Z|}
}$$

$$\boxed{
r_{under} = \frac{\left|\{(t, z): T_{indoor, z}[t] < 17.5\}\right|}{T \cdot |Z|}
}$$

$\varepsilon = 0.5$ °C 吸收传感器噪声、1R1C 建模误差和空间不均匀性——低于此值的偏差视为测量噪声而非真实舒适违反。

**舒适满意度**：

$$\mathrm{CS} = 1 - (r_{over} + r_{under})$$

目标：$r_{over} < 5\%$，$r_{under} < 5\%$，$\mathrm{CS} \geq 90\%$。

分位数感知 MPC（推导 27）以 P90 分位数强制执行舒适约束：若预报误差近似对称，开环违反率约 10%。MPC 的闭环反馈进一步压缩此值——当控制器检测到漂移，在下周期立即纠正——使实际超调率低于 5%。

### 3.5 三个指标的互补关系

| 指标 | 回答的问题 | 适用场景 | 目标 |
|------|-----------|---------|------|
| CHR | "室温是否安全远离地板？" | LP + MPC | $\geq 0.85$ |
| FSR | "室温是否稳定？" | LP + MPC | $= 1.0$ |
| $r_{over}$ / $r_{under}$ | "MPC 预报误差是否导致舒适违反？" | MPC only | $< 5\%$ |

三者联合构成竞赛答辩中对"最优化是否牺牲舒适度"的量化回答。单独的 C7 二元检查只能回答"是否可行"；CHR + FSR + 超调率回答"可行方案中哪个更舒适"。

---

## 4. 调度品质与 MPC 验证的闭环

### 4.1 调度变化惩罚对 MPC 行为的影响

MPC 在每个 48 h 滚动窗口中求解一个缩小版的运行 LP——调度变化惩罚同样适用于这些 48 h 子问题。当 $\lambda = 0$（无惩罚）时，MPC 可能产生跳跃式调度，表现为每隔几小时 CHP 和热泵出力大幅切换。随着 $\lambda$ 增大：

- $\lambda = 2$：小幅振荡消除，大爬坡仍可能发生（对应寒潮急升温时 CHP 集中降出力）。
- $\lambda = 5$：典型场景下振荡完全消除，仅保留由负荷和电价驱动的合理爬坡。
- $\lambda = 10$：调度过于平滑，可能延迟合理的出力调整（如早晨升温后热泵应降出力但被惩罚抑制）。

MPC 的 48 h 窗口使惩罚的标定更为重要——如果 $\lambda$ 过大，控制器在前 12 h 平滑但后 36 h 累积供需不匹配；如果 $\lambda$ 过小，控制器每 1 h 可能切换控制策略，导致执行器（热泵变频器、CHP 燃料阀）无法跟踪。

### 4.2 舒适品质指标闭合 MPC 验证环

P7 描述了 ThermaNexus 的三级验证结构：

1. **投资 LP** 验证"容量够不够"（开环，使用完美气象数据）。
2. **运行 LP** 验证"全季调度是否可行"（开环，3624 h 连续时序）。
3. **MPC 闭环仿真** 验证"闭环控制 + 预测不确定性 + 模型误差下是否仍然鲁棒"。

舒适品质指标在第三级验证中扮演关键角色：如果在 thermasim 异构仿真闭环中，CHR < 0.85 或 $r_{under} > 5\%$，说明 MPC 对模型误差不够鲁棒——此时需要收紧舒适约束（如将下界从 18 °C 移至 19 °C）或增加热源容量余量。

### 4.3 thermasim 异构仿真中的地面真值

thermasim 的闭环仿真（P13 教程）使用与 thermanexus 不同的物理模型——2R1C 建筑热动态、非线性管网水力学、连续非线性 COP、传感器噪声——为舒适品质提供独立于 thermanexus 内部模型的**地面真值**（ground truth）。

能耗仿真与优化模型使用不同的物理假设，这一"异构建模原则"（thermasim/CLAUDE.md）的用意是：若 MPC 在 1R1C 简化模型上计算的调度方案注入 2R1C + 非线性水力仿真后，室内温度仍然满足 CHR、FSR 和超调率目标，则证明控制策略对模型误差具有鲁棒性。反之，若仿真中舒适指标不合格，说明 MPC 过度依赖简化模型的精度，系统需要增加保守余量。

这个闭环将 §2 的调度变化惩罚和 §3 的舒适品质指标变为**可操作**的调参工具——不是哲学上论证"我们的调度更平滑"，而是数值上证明"惩罚系数 $\alpha = 5$ + P90 分位数边界在异构仿真中仍然维持 CHR > 0.90 和 CS > 95%"。

---

## 5. 在项目代码中的位置

### 5.1 调度变化惩罚

| 组件 | 文件路径 | 说明 |
|------|---------|------|
| 成本目标构建器 | `thermanexus/optimization/objectives.py` | `build_cost_objective()` 中实现了 L2 版本（现为二次型，Sprint 3），从其 `config.optimization.dispatch_variation_penalty` 读取 $\alpha$ |
| 约束工厂接口 | `thermanexus/optimization/constraints/_registry.py` | L1 版本计划作为注册约束工厂接入（Sprint 4），遵循 `@register("dispatch_variation_penalty")` 模式 |
| C5 爬坡硬约束 | `thermanexus/optimization/constraints/_ramp.py` | $|\Delta P| \leq r \cdot capacity$——与软惩罚共存 |
| 推导 | `docs/derivations/algorithm/20-dispatch-variation-penalty.md` | L1/L2 设计、系数标定、成本上界定理 |
| 跨学科引用 | `docs/derivations/cross-disciplinary/X5-verhelst-cop-empirical-validation.md` | Verhelst (2012) 成本平坦性证据在 ThermaNexus 场景中的适用性论证 |

### 5.2 舒适品质指标

| 组件 | 文件路径 | 说明 |
|------|---------|------|
| comfort_satisfaction_hours | `thermanexus/analysis/comfort_quality.py` | CSH（推导 32 中称为"CHR 的简化形式"） |
| temperature_volatility | `thermanexus/analysis/comfort_quality.py` | 逐时室内温度标准差 |
| overshoot_frequency | `thermanexus/analysis/comfort_quality.py` | 超调小时计数 |
| API 路由 | `orchestration/api/routes/analysis.py` | `GET /api/analysis/comfort`（计划） |
| 前端面板 | `frontend/components/analysis/ComfortPanel.tsx` | CHR 柱状图 + 逐区 $\sigma_z$ 误差棒 + 超调率时序（计划） |
| 推导 | `docs/derivations/algorithm/32-comfort-quality-metrics.md` | CHR/FSR/超调率的完整定义、统计置信区间、LP 接口 |
| 物理基础 | `docs/derivations/physics/A1-1r1c-building-model.md` | 1R1C 建筑时间常数 $\tau = 50$--$200$ h，为热惯性抑制波动提供物理基础 |

### 5.3 相关教程与推导

- **P7**（MPC 架构）：三级时间闭环（投资→运行→MPC），thermasim 异构仿真闭环验证
- **P4**（集中供热物理基础）：1R1C 建筑模型与舒适动态
- **P13**（thermasim 异构仿真建模）：thermasim 的 2R1C、非线性水力学、传感器噪声模型——提供舒适品质的地面真值
- **推导 20**（[../derivations/algorithm/20-dispatch-variation-penalty.md](../derivations/algorithm/20-dispatch-variation-penalty.md)）：调度变化惩罚的完整推导
- **推导 32**（[../derivations/algorithm/32-comfort-quality-metrics.md](../derivations/algorithm/32-comfort-quality-metrics.md)）：舒适品质统计指标的完整推导
- **推导 27**（分位数感知 MPC，规划中）：P90 分位数用于舒适约束——为 §3.4 超调率的预报误差传播提供形式化框架

---

## 6. 习题

**习题 1（L1 惩罚计算）**。某热泵 3 小时内的调度序列为 $[60, 0, 60]$ MW。取 L1 惩罚系数 $\alpha = 5$ CNY/MW。

(a) 计算该序列的 L1 变化惩罚（总惩罚值，单位 CNY）。
(b) 如果改用平滑调度 $[40, 40, 40]$ MW，L1 变化惩罚是多少？
(c) 两种调度方案的总供热量相同（各 120 MWh）。平滑方案比振荡方案在总成本上增加了多少？这部分增量在总燃料成本（假设 0.7 CNY/kWh，COP=3.0）中占比多少？

**习题 2（舒适品质指标分析）**。某 zone 24 h 室内温度序列如下（单位 °C）：

$$[19.5, 19.3, 20.1, 22.4, 21.8, 20.5, 19.0, 18.6, 18.2, 18.0, 17.8, 18.5, 19.2, 20.0, 21.0, 21.5, 21.8, 22.1, 21.5, 20.5, 19.8, 19.5, 19.2, 19.0]$$

(a) 该 zone 的 CHR 是多少？（取 $\theta_{buf} = 2$ °C，即 $T_{indoor} \geq 20$ °C 为舒适）
(b) 计算 $\sigma_z$（样本标准差）。该值满足 FSR 的 $\sigma_{max} < 0.5$ °C 目标吗？如果 $\sigma_z = 0.63$ °C，高波动意味着什么——即使所有温度都在 [17.8, 22.4] °C 以内？
(c) 检查超调和欠调小时数（容差 $\varepsilon = 0.5$ °C）。是否存在真正的舒适违反？
(d) 从该序列中你能发现什么模式？第 6--12 小时发生了什么？这可能是什么原因造成的？

**习题 3（L1 vs L2 设计选择）**。

(a) 推导 20 为什么选择 L1 范数作为投资 LP 和运行 LP 的默认惩罚？列出 L1 相对 L2 在 LP 实现中的优势。
(b) L2 惩罚在何种场景下优于 L1？为什么推导 20 推荐 MPC 阶段使用 L2？
(c) 如果运行 LP 使用 L2（而非 L1），需要多少段 SOS2 分段线性近似才能将近似误差控制在 2% 以内？（参考推导 20 §3.3：$K=3$ 时误差 $\leq 3\%$，$K=4$ 时误差 $\leq 1.6\%$）

**习题 4（惩罚系数标定）**。某南方新建场景：$C_{fuel} = 30 \times 10^6$ CNY/季，无惩罚 LP 的累积爬坡 $R = 80,000$ MW。目标惩罚占比 $r_{penalty} = 0.01$。

(a) 使用标定公式计算 $\alpha$。
(b) 如果改为 $r_{penalty} = 0.005$（更保守），$\alpha$ 是多少？改为 $r_{penalty} = 0.02$（更激进），$\alpha$ 是多少？
(c) 讨论：如果 $R$ 被低估（实际爬坡更大），$\alpha$ 被高估的后果是什么？如果 $R$ 被高估，$\alpha$ 被低估的后果是什么？

**习题 5（综合思考题）**。考虑以下场景：MPC 闭环仿真运行在一个 $|Z| = 4$ 个 zone 的场景上，经过 3624 h 仿真后得到：

- CHR = 0.91（全部 zone 平均水平）
- Zone A: $\sigma_A = 0.32$ °C，Zone B: $\sigma_B = 0.48$ °C，Zone C: $\sigma_C = 0.29$ °C，Zone D: $\sigma_D = 0.61$ °C
- $r_{under} = 2.1\%$（集中在 Zone D），$r_{over} = 0.3\%$

(a) FSR 是多少？整体舒适品质是否合格？
(b) Zone D 同时出现高 $\sigma$ 和高 $r_{under}$——可能的物理解释是什么？（提示：考虑建筑类型——Zone D 可能是轻质钢结构，$\tau \approx 40$ h，而其他 zone 为重质砖混，$\tau \approx 120$ h）
(c) 作为系统设计者，你会如何改善 Zone D 的舒适品质？至少提出两种独立方案，并讨论各自的代价（成本、能耗、碳排放）。

---

## 参考文献

- Charnes, A., Cooper, W. W., & Ferguson, R. O. (1955). Optimal estimation of executive compensation by linear programming. *Management Science*, 1(2), 138--151.
- Verhelst, C., Logist, F., Van Impe, J., & Helsen, L. (2012). Study of the optimal control problem formulation for modulating air-to-water heat pumps connected to a residential floor heating system. *Energy and Buildings*, 45, 43--53. DOI: 10.1016/j.enbuild.2011.10.015.
- ISO 7730:2005. *Ergonomics of the thermal environment -- Analytical determination and interpretation of thermal comfort using calculation of the PMV and PPD indices and local thermal comfort criteria*. International Organization for Standardization.
- ISO 13790:2008. *Energy performance of buildings -- Calculation of energy use for space heating and cooling*. International Organization for Standardization.
- Wilson, E. B. (1927). Probable inference, the law of succession, and statistical inference. *Journal of the American Statistical Association*, 22(158), 209--212.
- 本项目：`docs/derivations/algorithm/20-dispatch-variation-penalty.md`——调度波动惩罚的完整推导（L1/L2 设计、系数标定、成本上界定理）。
- 本项目：`docs/derivations/algorithm/32-comfort-quality-metrics.md`——舒适品质统计指标的完整推导（CHR/FSR/超调率 + 置信区间 + LP 接口）。
- 本项目：`thermanexus/optimization/objectives.py`——`build_cost_objective()` 中的调度变化惩罚实现。
- 本项目：`thermanexus/analysis/comfort_quality.py`——CSH/TV/OF 三个纯函数的实现。
- 本项目：`DECISIONS.md` D20（两阶段分解）、D22（$\varepsilon$-约束 Pareto）、D26（MPC 鲁棒性降级）。
- 本项目：P7 教程（`reports/260624/tutorial/P7-model-predictive-control.md`）——MPC 架构与三级验证环。
- 本项目：P13 教程（`reports/260624/tutorial/P13-numerical-simulation-heterogeneous-modeling.md`）——thermasim 异构仿真建模。
