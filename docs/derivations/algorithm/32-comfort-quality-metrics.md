# 32 -- 舒适品质统计指标：约束裕度、温度波动与超调频次

> 与推导体系的关系：舒适约束 C7 强制 $T_{\mathrm{indoor}} \in [18, 22]$ °C，其物理基础为 A1（1R1C 瞬态温度递推）。本推导定义三个后处理统计指标，将"约束满足"翻译为可量化的舒适品质度量，支撑 MPC 分位数策略（推导 27 规划中）的舒适保障声称。

## 目录

1. [问题陈述](#1-问题陈述)
2. [指标 1：约束裕度比 (CHR)](#2-指标-1约束裕度比-chr)
3. [指标 2：温度波动满意度 (FSR)](#3-指标-2温度波动满意度-fsr)
4. [指标 3：超调/欠调频次 (MPC)](#4-指标-3超调欠调频次-mpc)
5. [统计置信区间](#5-统计置信区间)
6. [LP 接口](#6-lp-接口)
7. [参考文献](#7-参考文献)

---

## 1. 问题陈述

ThermaNexus 运行 LP 在所有时段 $t = 1, \ldots, T$ 和所有热力区 $z = 1, \ldots, |Z|$ 上强制：

$$T_{\mathrm{min}} \leq T_{\mathrm{indoor},z}[t] \leq T_{\mathrm{max}}, \quad T_{\mathrm{min}} = 18\text{ °C},\; T_{\mathrm{max}} = 22\text{ °C}$$

这是约束 C7（`add_comfort_constraint`），在操作 LP 和 MPC 阶段生效。作为硬约束，C7 保证解可行——但"约束满足"不等于"舒适良好"。两类信息丢失：

1. **约束裕度不可见**：$T_{\mathrm{indoor}} = 18.1$ °C 和 $T_{\mathrm{indoor}} = 20.5$ °C 均满足下界，但前者仅高出 0.1 °C——预报误差 0.2 °C 即可触发实际室温跌破 18 °C。LP 目标函数（min 成本 + 排放惩罚）不含舒适度项，不区分两者。
2. **时序动态被压缩**：$T_{\mathrm{indoor}}$ 逐时值的波动、极端值和空间分布被二元满足/违反判定掩盖。

本推导定义三个统计指标，以 LP 解的后处理计算回复这些信息。三个指标各自捕获舒适品质的一个独立维度，联合构成竞赛答辩中对"最优化是否牺牲舒适度？"的量化回答。

三个维度：

1. **约束裕度**（headroom）：室温距 18 °C 地板的距离——裕度越大，抗预报误差鲁棒性越强。
2. **温度波动**（fluctuation）：室温的逐时标准差——频繁 18-22-18 °C 循环即使界内也不舒适（ISO 7730:2005 的 drift rate 判据）。
3. **超调频次**（overshoot frequency）：MPC 中预报误差导致实际室温超出 22 °C 的小时占比——LP 解中此值为零（硬约束保证）；仅对 MPC 闭环仿真有意义。

---

## 2. 指标 1：约束裕度比 (CHR)

### 2.1 裕度定义

定义逐时裕度为室温与下界之差：

$$h_z[t] = T_{\mathrm{indoor},z}[t] - T_{\mathrm{min}} \quad [\text{°C}], \quad T_{\mathrm{min}} = 18\text{ °C} \tag{1}$$

将 $h_z[t]$ 分为三个区间：

| 区间 | 条件 | 物理含义 |
|:---|:---|:---|
| 舒适 (comfortable) | $h_z[t] \geq \theta_{\mathrm{buf}}$ | 室温距下界有充足缓冲 |
| 临界 (marginal) | $0 \leq h_z[t] < \theta_{\mathrm{buf}}$ | 满足约束但缓冲不足——预报误差敏感 |
| 违反 (violation) | $h_z[t] < 0$ | 不可行——LP 不应出现，若出现表明建模错误或 infeasibility |

其中 $\theta_{\mathrm{buf}} = 2$ °C 为缓冲阈值——即 $T_{\mathrm{indoor}} \geq 20$ °C。选取依据：ISO 7730:2005 A 类热舒适允许的操作温度漂移为 $\pm 1.0$ °C；取 2 °C 为保守缓冲，足以吸收典型 1R1C 参数标定误差（$\pm 0.5$ °C，A4 误差界）和逐时气象预报误差（$\pm 1.0$ °C，推导 25 TFT MAPE）。

### 2.2 舒适裕度比

**定义 1**（舒适裕度比，Comfort Headroom Ratio）：

$$\boxed{
\mathrm{CHR} = \frac{\left|\{(t, z): h_z[t] \geq \theta_{\mathrm{buf}}\}\right|}{T \cdot |Z|}
} \tag{2}$$

即所有 zone-时刻对中室温 $\geq 20$ °C 的比例。CHR $\in [0, 1]$，越大越好。

**目标**：$\mathrm{CHR} \geq 0.85$——至少 85% 的 zone-时刻处于舒适区间。

### 2.3 LP 解的典型 CHR 值与解释

在纯 LP（投资或操作阶段）中，CHR 的期望行为由优化问题的结构决定：

**命题**（LP 不主动压低下界）：在 ThermaNexus 的成本最小化 LP 中，$T_{\mathrm{indoor}}$ 仅通过 C7 的上下界（$[18, 22]$ °C）与目标函数间接关联——目标函数不含室内温度的显式项。$T_{\mathrm{indoor}}$ 由热平衡约束 C2 和 1R1C 瞬态递推确定，是供热量 $Q_{\mathrm{supply}}$ 的结果而非决策变量。LP 无动机将 $T_{\mathrm{indoor}}$ 压至 18 °C——压低室温意味着少供热，但少供热会导致下一时间步的 $T_{\mathrm{indoor}}$ 下降，触发更大的供热需求以满足下界。在稳态附近，$Q_{\mathrm{supply}} \approx Q_{\mathrm{loss}}$，$T_{\mathrm{indoor}}$ 趋向于 $T_{\mathrm{out}}$ 和供热功率平衡的自然温度——通常为 19–21 °C，视建筑参数和室外温度而定。

因此，LP 解的 CHR 通常为 0.90–0.95——仅极端寒潮日（$T_{\mathrm{out}} \approx -25$ °C）或热源容量接近饱和时，$T_{\mathrm{indoor}}$ 才被迫接近 18 °C 下界。18 °C 地板是安全约束而非主动约束（binding constraint）——与 C1（热源容量上限）或 C3（储热 SOC 上下界）不同，C7 下界在大部分时段非紧。

**临界小时诊断**：$h_z[t] \in [0, 2)$ °C 的那些 zone-时刻指示两种情形：(a) 寒潮高峰——供热系统满负荷运行，$T_{\mathrm{indoor}}$ 被推至下界；或 (b) 储热 SOC 耗尽后的裸奔时段——系统丧失缓冲能力。临界小时的空间-时间分布是容量充足性诊断的直接输入。

---

## 3. 指标 2：温度波动满意度 (FSR)

### 3.1 逐区温度波动

定义 zone $z$ 的室内温度逐时标准差：

$$\boxed{
\sigma_z = \sqrt{\frac{1}{T - 1} \sum_{t=1}^{T} \left(T_{\mathrm{indoor},z}[t] - \bar{T}_{\mathrm{indoor},z}\right)^2}
} \tag{3}$$

其中 $\bar{T}_{\mathrm{indoor},z} = \frac{1}{T} \sum_t T_{\mathrm{indoor},z}[t]$。使用样本标准差（$T-1$ 分母）以给出总体方差的无偏估计。

### 3.2 物理基础：建筑热惯性自然抑制波动

$\sigma_z$ 不会大——建筑的一阶热惯性（1R1C，推导 A1 §2.6）充当低通滤波器。在 1 小时步长下，最大逐时温度变化为（A1 式）：

$$\Delta T_{\mathrm{in, max}} \approx \frac{\Delta t}{\tau} \cdot \Delta T_{\mathrm{driving}}$$

取最轻原型 $\tau_{\mathrm{min}} \approx 40$ h（residential_light），极端驱动温差 $\Delta T_{\mathrm{driving}} \approx 40$ K（$T_{\mathrm{out}}$ 从 20 °C 骤降至 $-20$ °C），逐时变化上限为 $1/40 \times 40 = 1.0$ K。对典型冬季日温差变化（$\Delta T_{\mathrm{driving}} \approx 10$ K），逐时变化 $\leq 0.25$ K。因此，即使 LP 的逐时供热调度有较大波动，传递到 $T_{\mathrm{indoor}}$ 的波动已被 $\tau$ 显著衰减——预期 $\sigma_z \approx 0.2$–$0.4$ °C。

### 3.3 波动满意度

**定义 2**（波动满意度，Fluctuation Satisfaction Rate）：

$$\boxed{
\mathrm{FSR} = \frac{\left|\{z \in Z: \sigma_z < \sigma_{\mathrm{max}}\}\right|}{|Z|}
} \tag{4}$$

其中 $\sigma_{\mathrm{max}} = 0.5$ °C。选取依据：ISO 7730:2005 A 类要求 $T_{\mathrm{op}}$ 的循环幅度（cyclic amplitude）$< 1.0$ K，其标准差约为幅度的 $1/\sqrt{2}$（对正弦近似）$\approx 0.71$ K。取 $\sigma_{\mathrm{max}} = 0.5$ °C 留出安全裕度。

**目标**：$\mathrm{FSR} = 1.0$——所有 zone 的逐时温度标准差均在 0.5 °C 以内。在正常供暖运行中，建筑热惯性保证此条件松弛满足。若 $\mathrm{FSR} < 1.0$，需检查：是否存在供热调度振荡（dispatch oscillation）——推导 20 的 L1/L2 调度变化惩罚可抑制此现象；或 zone 聚合中是否存在异质性过强（轻质 + 重质建筑混在同一 zone）导致轻质建筑主导波动。

---

## 4. 指标 3：超调/欠调频次 (MPC)

### 4.1 MPC 中的预报误差与舒适违反

LP 操作阶段使用完美气象数据（ERA5 再分析），C7 硬约束保证 $T_{\mathrm{indoor}}$ 永不出界——超调率和欠调率均为零。但在 MPC 闭环仿真中，控制器每周期使用 TFT 预报（推导 25）求解 48h 有限时域 LP——预报误差使实际 $T_{\mathrm{indoor}}$ 可能偏离约束区间。

预报误差的两个方向：

- **P50 预报低估需求**：TFT 中位数预报 $\approx 50\%$ 概率低估实际负荷 → MPC 供热量不足 → $T_{\mathrm{indoor}}$ 漂移至 18 °C 以下。
- **P50 预报高估需求** → 供热量过剩 → $T_{\mathrm{indoor}}$ 超出 22 °C。

分位数感知 MPC（推导 27，规划中）以 P90 分位数强制执行舒适约束：若预报误差近似对称，$P(T_{\mathrm{actual}} > \hat{T}_{\mathrm{P90}}) \approx 0.1$。MPC 的闭环反馈将违反率进一步压缩——当控制器在下周期检测到漂移，立即纠正——使实际超调率低于开环 10% 名义值。

### 4.2 定义

**定义 3**（超调率与欠调率）：

$$\boxed{
r_{\mathrm{over}} = \frac{\left|\{(t, z): T_{\mathrm{indoor},z}[t] > T_{\mathrm{max}} + \varepsilon\}\right|}{T \cdot |Z|}
} \tag{5}$$

$$\boxed{
r_{\mathrm{under}} = \frac{\left|\{(t, z): T_{\mathrm{indoor},z}[t] < T_{\mathrm{min}} - \varepsilon\}\right|}{T \cdot |Z|}
} \tag{6}$$

其中 $\varepsilon = 0.5$ °C 为测量容差（吸收传感器噪声、1R1C 建模误差和空间不均匀性——ISO 7730 规定垂直空气温差 $\leq 3$ K，但 $T_{\mathrm{indoor}}$ 为集总节点近似）。低于 $\varepsilon$ 的偏差视为测量噪声而非真实舒适违反。

**舒适满意度**：

$$\mathrm{CS} = 1 - (r_{\mathrm{over}} + r_{\mathrm{under}}) \tag{7}$$

**目标**：$r_{\mathrm{over}} < 5\%$，$r_{\mathrm{under}} < 5\%$，$\mathrm{CS} \geq 90\%$。

### 4.3 对 LP 解的适用性

对非 MPC 的 LP 解（投资 LP、操作 LP），C7 为硬约束，故 $r_{\mathrm{over}} = r_{\mathrm{under}} = 0$——两个指标退化为平凡值。此时仅 CHR 和 FSR 提供有意义的舒适品质信息。超调/欠调率仅对 MPC 闭环仿真（含 TFT 预报误差传播）具有诊断价值。

---

## 5. 统计置信区间

LP 解是确定性的——给定同一份 `model_input`，解唯一（HiGHS 的 deterministic 模式）。但 CHR、$\sigma_z$、$r_{\mathrm{over}}$ 是统计量——在有限样本 $T$ 上估计，受抽样变异影响。以下给出各指标的 95% 置信区间，供竞赛报告中的误差棒绘制。

### 5.1 CHR 的置信区间（二项比例）

CHR 为 $N = T \cdot |Z|$ 次 Bernoulli 试验的成功比例（"舒适小时"）。标准二项比例的渐近正态置信区间（Wald 方法，$N \gg 30$ 时有效）：

$$\mathrm{CHR} \pm z_{0.025} \sqrt{\frac{\mathrm{CHR} \cdot (1 - \mathrm{CHR})}{T \cdot |Z|}} \tag{8}$$

其中 $z_{0.025} = 1.96$（标准正态 97.5 分位数）。

对典型操作 LP：$T = 3624$，$|Z| = 4$，$N = 14496$。若 $\mathrm{CHR} = 0.90$：

$$\mathrm{CI}_{95\%} = 0.90 \pm 1.96 \sqrt{\frac{0.90 \times 0.10}{14496}} = 0.90 \pm 0.0049$$

区间宽度 $< 0.01$——在大 $N$ 下 CHR 估计极为精确。

对投资 LP（典型日聚类，$K = 12$，$T = 288$，$|Z| = 4$，$N = 1152$）：$\mathrm{CHR} = 0.90 \Rightarrow \mathrm{CI}_{95\%} = 0.90 \pm 0.017$——仍足够精确。

### 5.2 $\sigma_z$ 的置信区间（$\chi^2$ 分布）

假设 $T_{\mathrm{indoor}}$ 近似正态（在大 $T$ 下由中心极限定理支持），样本方差 $(T-1)\sigma_z^2 / \sigma_{\mathrm{true}}^2 \sim \chi^2_{T-1}$。总体方差 $\sigma_{\mathrm{true}}^2$ 的 95% 置信区间：

$$\left(\frac{(T-1)\sigma_z^2}{\chi^2_{0.025, T-1}},\; \frac{(T-1)\sigma_z^2}{\chi^2_{0.975, T-1}}\right) \tag{9}$$

对典型操作 LP（$T = 3624$，$\nu = 3623$），大 $\nu$ 下 $\chi^2$ 正态近似：$\chi^2_{\alpha, \nu} \approx \nu + z_\alpha \sqrt{2\nu}$。得：

$$\chi^2_{0.025, 3623} \approx 3623 - 1.96 \sqrt{7246} \approx 3456, \quad \chi^2_{0.975, 3623} \approx 3623 + 1.96 \sqrt{7246} \approx 3790$$

代入式 (9)：

$$\sigma_{\mathrm{true}} \in \sigma_z \cdot \left[\sqrt{\frac{3623}{3790}},\; \sqrt{\frac{3623}{3456}}\right] \approx \sigma_z \cdot [0.978,\; 1.024]$$

对 $\sigma_z = 0.3$ °C：$\mathrm{CI}_{95\%} \approx [0.293,\; 0.307]$ °C——区间宽度 $< 0.015$ °C，统计上高度可靠。

### 5.3 超调率的置信区间

$r_{\mathrm{over}}$ 和 $r_{\mathrm{under}}$ 同为二项比例，置信区间结构同式 (8)。但由于 MPC 场景下的超调率为小概率事件（目标 $< 5\%$），Wald 区间在小 $p$ 时覆盖不足。推荐使用 Wilson 得分区间：

$$\frac{\hat{p} + \frac{z^2}{2N} \pm z \sqrt{\frac{\hat{p}(1-\hat{p})}{N} + \frac{z^2}{4N^2}}}{1 + \frac{z^2}{N}} \tag{10}$$

其中 $\hat{p} = r_{\mathrm{over}}$（或 $r_{\mathrm{under}}$），$z = 1.96$。对一季 MPC 仿真（$N = 14496$），Wilson 区间与 Wald 区间在小 $p$ 处差异约 5%——Wilson 下界更保守，适合竞赛答辩的保守声称。

---

## 6. LP 接口

### 6.1 数据结构

```python
from dataclasses import dataclass


@dataclass
class ComfortMetrics:
    """Comfort quality metrics post-processed from LP/MPC solution.

    Attributes
    ----------
    chr : float
        Comfort Headroom Ratio -- fraction of zone-hours with
        T_indoor >= 20 °C.  Range [0, 1]; target >= 0.85.
    fsr : float
        Fluctuation Satisfaction Rate -- fraction of zones with
        intra-zone std dev < 0.5 °C.  Range [0, 1]; target = 1.0.
    sigma_mean : float
        Mean across zones of per-zone indoor temperature standard
        deviation [°C].  Expected 0.2--0.4 °C.
    overshoot_rate : float or None
        Fraction of zone-hours with T_indoor > 22.5 °C (MPC only).
        None for pure LP where C7 is a hard constraint.
    undershoot_rate : float or None
        Fraction of zone-hours with T_indoor < 17.5 °C (MPC only).
        None for pure LP where C7 is a hard constraint.
    chr_ci95 : tuple[float, float]
        Wald 95% CI for CHR (binomial proportion).
    sigma_ci95 : tuple[float, float]
        Chi-squared 95% CI for sigma_mean.
    """
    chr: float
    fsr: float
    sigma_mean: float
    overshoot_rate: float | None
    undershoot_rate: float | None
    chr_ci95: tuple[float, float]
    sigma_ci95: tuple[float, float]
```

### 6.2 计算函数

```python
def compute_comfort_metrics(
    solve_result,   # SolveResult (has attribute access to T_indoor[z,t])
    model_input,    # ModelInput (provides |Z|, T for dimension context)
    *,
    mpc_mode: bool = False,
    buffer_threshold: float = 2.0,
    sigma_max: float = 0.5,
    overshoot_tolerance: float = 0.5,
) -> ComfortMetrics:
    """Post-process LP/MPC solution to compute comfort quality metrics.

    Parameters
    ----------
    solve_result : SolveResult
        Must expose ``x_T_indoor`` as dict-like (zone, t) -> float [°C].
    model_input : ModelInput
        Provides zone set Z and time set T for dimension handling.
    mpc_mode : bool
        If True, compute overshoot/undershoot rates (C7 not hard in MPC).
        If False, overshoot_rate and undershoot_rate are set to None.
    buffer_threshold : float
        theta_buf [°C] for CHR computation (default 2.0).
    sigma_max : float
        sigma_max [°C] for FSR computation (default 0.5).
    overshoot_tolerance : float
        epsilon [°C] for overshoot/undershoot measurement tolerance
        (default 0.5).

    Returns
    -------
    ComfortMetrics
    """
```

### 6.3 消费端

- **API 路由** `GET /api/analysis/comfort`：接收 `SolveResult`，返回 `ComfortMetrics` JSON。
- **前端舒适面板**（`components/analysis/ComfortPanel.tsx`）：渲染 CHR 柱状图 + 逐区 $\sigma_z$ 误差棒 + MPC 场景的超调率时序。
- **LLM 协同驾驶**（`analysis/explain.py`）：当 CHR < 0.85 或 $\mathrm{FSR} < 1.0$ 时，输出约束裕度不足的自然语言诊断。

---

## 7. 参考文献

1. **C7 舒适约束**：`thermanexus/optimization/constraints/_comfort.py`——$T_{\mathrm{indoor}} \in [18, 22]$ °C 硬约束，操作 LP 和 MPC 阶段生效。
2. **A1 1R1C 建筑模型**：[`docs/derivations/physics/A1-1r1c-building-model.md`](../physics/A1-1r1c-building-model.md)——§2.6 建筑时间常数 $\tau = 50$–$200$ h，证明逐时温度变化 $< 1$ K，为 §3.2 热惯性抑制波动的物理基础。
3. **推导 27 分位数感知 MPC**（规划中，Sprint 4）：P90 分位数用于舒适约束（保守），P50 用于成本报告（无偏）——为 §4 超调/欠调频次的预报误差传播提供形式化框架。当前文档中 P90 的 10% 名义超调率引用自此规划的声称。
4. **推导 09 MPC 递归可行性**：[`docs/derivations/algorithm/09-mpc-recursive-feasibility.md`](09-mpc-recursive-feasibility.md)——命题 1 证明 $T_{\mathrm{indoor}} \in [T_{\mathrm{min}}, T_{\mathrm{max}}]$ 的控制不变性；最坏工况 1h 温降 $\leq 0.84$ °C（供暖季），为波动上界提供独立验证。
5. **推导 20 调度变化惩罚**：[`docs/derivations/algorithm/20-dispatch-variation-penalty.md`](20-dispatch-variation-penalty.md)——L1/L2 相邻时段调度变化惩罚消除集中式振荡，若 FSR < 1.0 需检查调度振荡诊断。
6. ISO 7730:2005. *Ergonomics of the thermal environment -- Analytical determination and interpretation of thermal comfort using calculation of the PMV and PPD indices and local thermal comfort criteria*. International Organization for Standardization, 2005.——A 类热舒适的操作温度漂移 $\pm 1.0$ K、循环幅度 $< 1.0$ K、垂直空气温差 $\leq 3$ K。
7. ISO 13790:2008. *Energy performance of buildings -- Calculation of energy use for space heating and cooling*. International Organization for Standardization, 2008.——1R1C 简化逐时方法的规范性出处，ThermaNexus 建筑模型的国际标准溯源。
8. Wilson, E. B. (1927). Probable inference, the law of succession, and statistical inference. *Journal of the American Statistical Association*, 22(158), 209--212. DOI: 10.1080/01621459.1927.10502953.——Wilson 得分二项置信区间（式 10），小 $p$ 覆盖优于 Wald。

---

*本推导用于竞赛报告附录 A.32，支撑 §4.3 舒适品质保障的声称。消耗方：`thermanexus/analysis/comfort_quality.py`（后处理函数）+ `thermanexus/api/routes/analysis.py`（API 路由）+ `frontend/components/analysis/ComfortPanel.tsx`（前端面板）。*
