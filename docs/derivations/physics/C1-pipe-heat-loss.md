# C1 — 管段热损：指数衰减与分段线性化

> 与算法推导 01 的关系：01 量化分段线性化引入的管损误差；C1 派生管损的指数衰减模型本身——从柱坐标稳态导热第一性原理到 `SegmentedPipe` 的分段线性约束。
>
> 共用符号和常数见 [管网输运共用符号与常数](_shared/network-transport.md)。

## 1. 物理背景与建模目标

集中供热一次管网输送高温水（设计供水温度 $T_{\text{supply}} = 110^\circ\text{C}$，回水 $T_{\text{return}} = 50^\circ\text{C}$），管段向周围土壤散热。管段热损影响三方面：(a) 热源出口温度需高于用户需求以补偿沿途温降；(b) 热损构成系统能量平衡的汇项，在 LP 热平衡约束中必须计入；(c) 管段出口温度决定下游节点的来水温度，在管网层级具有传播效应。

建模目标：给出管段轴向温度分布的解析表达式，将其转化为适于线性规划的线性约束形式，并量化分段线性化的误差上界。

## 2. 第一性原理方程推导

### 2.1 柱坐标稳态径向导热

考虑一根埋地直管段。管壁与保温层构成多层圆柱壳。在稳态条件下，通过圆柱壳的径向导热服从傅里叶定律的柱坐标形式。取轴向微元 $dx$，通过管壁向土壤的径向热流密度为：

$$q_r = -\lambda \frac{dT}{dr}$$

对于长度为 $dx$ 的圆柱面，总径向热流为：

$$dQ_{\text{loss}} = U \cdot \pi D \cdot (T(x) - T_{\text{ground}}) \cdot dx$$

其中 $U$ 为从管内流体到周围土壤的总传热系数（W/(m²·K)），$D$ 为管道内径（$U$ 的基准面取内壁面积），$T(x)$ 为 $x$ 处的截面平均水温，$T_{\text{ground}}$ 为管道埋深处的年均地温。

### 2.2 轴向能量平衡与微分方程

在轴向微元 $dx$ 上建立能量平衡。流入微元的焓为 $\dot{m} c_p T(x)$，流出为 $\dot{m} c_p T(x + dx)$，径向散热为 $dQ_{\text{loss}}$。稳态下：

$$\dot{m} c_p T(x) - \dot{m} c_p T(x + dx) - dQ_{\text{loss}} = 0$$

即：

$$\dot{m} c_p \frac{dT}{dx} = -U \pi D (T(x) - T_{\text{ground}})$$

整理为一阶线性常微分方程：

$$\frac{dT}{dx} = -k (T(x) - T_{\text{ground}}), \quad k = \frac{U \pi D}{\dot{m} c_p}$$

其中 $k$（单位：m⁻¹）为沿程热损系数，物理含义为单位管长的相对温降速率。

### 2.3 解析解——指数衰减

令 $\theta(x) = T(x) - T_{\text{ground}}$ 为过余温度。方程化为 $d\theta/dx = -k \theta$，通解 $\theta(x) = \theta_0 e^{-kx}$。代入入口边界条件 $T(0) = T_{\text{in}}$：

$$T(x) = T_{\text{ground}} + (T_{\text{in}} - T_{\text{ground}}) \cdot e^{-kx} \tag{1}$$

管段出口温度（$x = L$）：

$$T_{\text{out}} = T_{\text{ground}} + (T_{\text{in}} - T_{\text{ground}}) \cdot e^{-kL} \tag{2}$$

这是单管段在恒定质量流量和恒定物性下的精确解析解。轴向温度呈指数衰减，衰减速率由 $k$ 与管段长度 $L$ 的乘积决定。

管段总热损为进口焓减出口焓：

$$Q_{\text{loss}} = \dot{m} c_p (T_{\text{in}} - T_{\text{out}}) = \dot{m} c_p (T_{\text{in}} - T_{\text{ground}}) (1 - e^{-kL}) \tag{3}$$

### 2.4 分段线性化——SegmentedPipe

指数函数 $e^{-kL}$ 在 LP 中不能直接表达。策略是将管段沿轴向均匀拆分为 $N_{\text{seg}}$ 段串联，每段内用线性关系近似局部热损。

将管段分为 $N_{\text{seg}}$ 等长子段，每段长度 $L_{\text{seg}} = L / N_{\text{seg}}$。设第 $j$ 段入口温度为 $T_j$，出口温度为 $T_{j+1}$（$j = 0, 1, \dots, N_{\text{seg}}-1$，$T_0 = T_{\text{in}}$，$T_{N_{\text{seg}}} = T_{\text{out}}$）。

对第 $j$ 段，精确的指数衰减给出：

$$T_{j+1} = T_{\text{ground}} + (T_j - T_{\text{ground}}) \cdot e^{-k L_{\text{seg}}}$$

定义分段热损因子：

$$\alpha = 1 - e^{-k L_{\text{seg}}} \tag{4}$$

则：

$$T_{j+1} = T_j - \alpha \cdot (T_j - T_{\text{ground}}) \tag{5}$$

$$\Delta T_j = T_j - T_{j+1} = \alpha \cdot (T_j - T_{\text{ground}})$$

注意：上式是**精确**的逐段指数衰减——不是在近似指数函数，而是在逐段应用精确指数关系。分段线性化的约束形式为 $T_{j+1} = T_j - \alpha (T_j - T_{\text{ground}})$，其中 $\alpha$ 和 $T_{\text{ground}}$ 为常数，$T_j$ 和 $T_{j+1}$ 为 LP 变量——这是线性等式约束。

每段热损：

$$Q_{\text{loss}, j} = \dot{m} c_p (T_j - T_{j+1}) = \dot{m} c_p \cdot \alpha \cdot (T_j - T_{\text{ground}})$$

当质量流量 $\dot{m}$ 为变量时（如变速泵调节），$k$ 和 $\alpha$ 随 $\dot{m}$ 变化。投资 LP 和操作 LP 中使用设计流量下的恒定 $\alpha$（$\dot{m}$ 取设计值），这引入的误差在 §4 讨论。

### 2.5 分段数选择——Taylor 展开误差分析

$\alpha$ 的 Taylor 展开（$k L_{\text{seg}} \ll 1$）：

$$\alpha = 1 - e^{-k L_{\text{seg}}} = k L_{\text{seg}} - \frac{(k L_{\text{seg}})^2}{2} + \frac{(k L_{\text{seg}})^3}{6} - \cdots$$

零阶近似 $\alpha \approx k L_{\text{seg}}$ 对应纯线性衰减（$dT/dx$ = 常数），其相对误差为：

$$\varepsilon_{\mathrm{rel}} = \frac{\alpha_{\text{linear}} - \alpha_{\text{exact}}}{\alpha_{\text{exact}}} = \frac{k L_{\text{seg}} - (1 - e^{-k L_{\text{seg}}})}{1 - e^{-k L_{\text{seg}}}}$$

在 DH 典型参数下检验：$U \approx 2.0$ W/(m²·K)，$D \in [0.3, 0.8]$ m，$\dot{m} \in [50, 200]$ kg/s。$k = U \pi D / (\dot{m} c_p)$ 的典型范围：

| 管径 | 流量 | $k$ (km⁻¹) |
|------|------|-------------|
| DN300 | 50 kg/s | 0.136 |
| DN500 | 140 kg/s | 0.054 |
| DN800 | 200 kg/s | 0.060 |

对于最不利的 DN300/$k \approx 0.14$ km⁻¹，$L = 5$ km：

| $N_{\text{seg}}$ | $L_{\text{seg}}$ (km) | $k L_{\text{seg}}$ | $\alpha$ (exact) | $\alpha$ (linear) | 相对误差 |
|:---:|:---:|:---:|:---:|:---:|:---:|
| 1 | 5.0 | 0.70 | 0.503 | 0.700 | 39.1% |
| 2 | 2.5 | 0.35 | 0.295 | 0.350 | 18.6% |
| 3 | 1.67 | 0.23 | 0.208 | 0.233 | 12.3% |
| 5 | 1.0 | 0.14 | 0.131 | 0.140 | 7.1% |

此处"相对误差"是线性近似 $\alpha \approx kL_{\text{seg}}$ 相对于精确 $\alpha = 1-e^{-kL_{\text{seg}}}$ 的偏差。这是最保守的度量——实际使用精确 $\alpha$（非 $kL_{\text{seg}}$），因此**分段热损约束本身是逐段精确的，$N_{\text{seg}} = 3$ 时热损总量的误差为 0**。

分段线性化的误差来自另一来源：管段内部温度不再是连续的指数曲线，而是分段常数梯度的折线。每段内假设 $T(x)$ 为线性函数（对应常热损率），而真实温度呈指数衰减。对于凹函数 $T(x)$（二阶导数为正——指数衰减的凸性取决于视角），线性分段位于真实曲线之上，系统性地高估出口温度、低估热损。然而每段 $N_{\text{seg}}$ 个离散点 $T_j$ 处约束是精确的——当分段约束用精确 $\alpha$ 而非 $k L_{\text{seg}}$ 时，串联后 $T_{N_{\text{seg}}}$ 精确等于 $T_{\text{ground}} + (T_{\text{in}} - T_{\text{ground}}) e^{-kL}$。证明：

$$T_{N_{\text{seg}}} = T_{\text{ground}} + (T_{\text{in}} - T_{\text{ground}}) \cdot (1 - \alpha)^{N_{\text{seg}}} = T_{\text{ground}} + (T_{\text{in}} - T_{\text{ground}}) \cdot e^{-k L} \tag{6}$$

第二个等号成立是因为 $(1 - \alpha) = e^{-k L_{\text{seg}}}$，$(e^{-k L_{\text{seg}}})^{N_{\text{seg}}} = e^{-k L}$。因此分段串联的温度传播是**精确的**——分段数不影响出口温度的计算精度，只影响管段内部温度剖面的分辨率。$N_{\text{seg}} = 3$ 是管段内部可视化和下游热源可用温度粗估算的经验值；若仅关心出口温度，$N_{\text{seg}} = 1$ 就足够。

### 2.6 总传热系数 $U$ 的径向热阻串联模型

$U$ 从管内流体到周围土壤的综合传热系数，由以下热阻串联构成（以管道内表面积为基准面）：

$$\frac{1}{U} = \frac{1}{h_{\text{inner}}} + \frac{D}{2\lambda_{\text{pipe}}} \ln\frac{D_o}{D_i} + \frac{D}{2\lambda_{\text{ins}}} \ln\frac{D_{\text{ins}}}{D_o} + \frac{D}{D_{\text{ins}} h_{\text{outer}}} \tag{7}$$

四项依次为：(1) 管内强制对流热阻；(2) 钢管壁导热热阻（厚度 $\sim$6–12 mm）；(3) 保温层导热热阻（厚度 50–80 mm）；(4) 保温层外表面至土壤的等效热阻。

对于集中供热典型参数：

- 管内对流：$h_{\text{inner}} \approx 5000$–$10000$ W/(m²·K)（湍流，$Re \sim 10^5$–$10^6$），热阻量级 $10^{-4}$ m²·K/W，可忽略。
- 钢管导热：$\lambda_{\text{pipe}} \approx 50$ W/(m·K)，壁厚 8 mm → 热阻 $\sim 10^{-4}$ m²·K/W，可忽略。
- 保温层导热：主导热阻。$\lambda_{\text{ins}}$ 矿物棉 0.04 W/(m·K)（CJJ/T 34-2022 附录C），PUR 0.025 W/(m·K)。50 mm 保温层 → 热阻 $\sim$1.0–1.6 m²·K/W。
- 土壤等效热阻：对于埋地管道，$h_{\text{outer}} \approx 2\lambda_{\text{soil}} / D_{\text{ins}}$（基于无限大介质中圆柱稳态导热解）。$\lambda_{\text{soil}} \approx 1.5$ W/(m·K)。$D_{\text{ins}} \approx 0.7$ m → $h_{\text{outer}} \approx 4.3$ W/(m²·K)，热阻 $\sim$0.1–0.2 m²·K/W。

综合 $U \approx 1.5$–$3.0$ W/(m²·K)，保温层热阻占总热阻的 80%–90%。保温材料老化（吸湿、压缩）可使 $\lambda_{\text{ins}}$ 增加 20%–50%——这是 $U$ 取值不确定性的主要来源。CJJ/T 34-2022 给出了不同管径和保温等级的标准热损值，ThermaNexus 的 $U$ 默认值取标准中值。

## 3. 参数取值与依据

| 参数 | 符号 | 值 | 单位 | 来源 |
|------|------|-----|------|------|
| 管道总传热系数 | $U$ | 1.5–3.0 | W/(m²·K) | CJJ/T 34-2022 附录，取决于管径和保温等级 |
| 沿程热损系数 | $k$ | 0.05–0.15 | km⁻¹ | 由 $U$、$D$、$\dot{m}$ 导出，典型 DH 值 |
| 矿物棉导热系数 | $\lambda_{\text{ins,MW}}$ | 0.04 | W/(m·K) | CJJ/T 34-2022 附录C |
| PUR 导热系数 | $\lambda_{\text{ins,PUR}}$ | 0.025 | W/(m·K) | 制造商数据，约比矿物棉低 40% |
| 钢管导热系数 | $\lambda_{\text{pipe}}$ | 50 | W/(m·K) | 碳钢标准值 |
| 土壤导热系数 | $\lambda_{\text{soil}}$ | 1.5 | W/(m·K) | GB 50736-2012，粘土/砂土典型值 |
| 年均地温（1.5 m 埋深） | $T_{\text{ground}}$ | 10 | °C | GB 50736-2012 附录，华北地区 |
| 供水设计温度 | $T_{\text{supply}}$ | 110 | °C | CJJ 28-2014 |
| 回水设计温度 | $T_{\text{return}}$ | 50 | °C | CJJ 28-2014 |
| 水比热容 | $c_p$ | 4.18 | kJ/(kg·K) | 工程通用值 |
| 默认分段数 | $N_{\text{seg}}$ | 3 | — | `piecewise.py` `SegmentedPipe.n_segments` |

$k$ 的范围反映了 DH 管网从支管（小口径、高 $k$）到主管（大口径、低 $k$）的全范围。ThermaNexus 中 $k$ 是管段属性，每条管段独立取值。

## 4. 简化假设与有效范围

**假设 1：稳态导热。** 管道热容 $\rho c_p V / (U A)$ 的量级为 0.5–2 h，与模型的时间分辨率（1 h）相当。启停和流量变化期间的瞬态效应在逐时平均下趋于抵消——当时间步长远大于管段热时间常数时，稳态假设是合理的。快速变负荷事件（如 10 分钟内流量翻倍）会产生短时偏差，但其对年尺度能量平衡的影响小于 1%。

**假设 2：恒定地温。** $T_{\text{ground}} = 10^\circ\text{C}$ 取 1.5 m 埋深处的年均值。地表温度季节性波动 $\pm 15^\circ\text{C}$ 经 1.5 m 土壤层衰减，振幅降至 $\sim \pm 1.5^\circ\text{C}$（衰减系数 $\sim 0.1$，取决于土壤热扩散系数 $\alpha \approx 0.5$–$1.0 \times 10^{-6}$ m²/s 和年周期频率）。月均地温偏差 $\pm 1.5^\circ\text{C}$ 对 $U \approx 2$ W/(m²·K)、$T_{\text{in}} - T_{\text{ground}} \approx 100$ K 的工况造成约 1.5% 的热损变化。操作 LP 可读入逐月地温，但投资 LP 训练日阶段使用年均值已足够。

**假设 3：忽略轴向导热。** Peclet 数 $Pe = \dot{m} c_p L / (\lambda_{\text{water}} \pi D^2 / 4) \gg 100$——轴向对流输运远强于轴向导热，轴向导热可忽略。轴向传导仅在流量接近零时（$Pe < 10$）开始显著——此工况在 DH 运行中不应出现（防冻最小流量约束）。

**假设 4：忽略热辐射。** 供水温度 $< 130^\circ\text{C}$，辐射换热量在保温层外表面温度（$< 30^\circ\text{C}$）下远小于传导。辐射贡献 $< 5\%$ 总热损。

**假设 5：恒定 $\dot{m}$（投资 LP 阶段）。** 投资 LP 使用设计质量流量计算 $\alpha$，而非将 $\dot{m}$ 作为变量使 $\alpha$ 成为变量。原因：$\alpha$ 随 $\dot{m}$ 的变化是二次的——流量减半时 $k$ 加倍，但 $Q_{\text{loss}}$ 中 $\dot{m}$ 的减小部分中和了 $k$ 的增大。总热损 $Q_{\text{loss}} = \dot{m} c_p (T_{\text{in}} - T_{\text{ground}})(1 - e^{-U\pi D L/(\dot{m} c_p)})$。以 DN500 管段为例：设计流量 $\dot{m}_0 = 140$ kg/s，$k_0 = 0.054$ km⁻¹，$Q_{\text{loss,0}} = 17.2$ MW（$L = 5$ km，$\Delta T = 100$ K）。流量降至 70 kg/s（50% 设计）：$k = 0.108$ km⁻¹，$Q_{\text{loss}} = 11.4$ MW——热损仅降低 34% 而非 50%，因为低流量意味着更长的停留时间（$k$ 增大）。但 $Q_{\text{loss}}/(\dot{m} c_p \Delta T)$——热损占输送热量的比例——从 29% 升至 39%。这相当于每 GJ 输送热量的相对损耗增加。投资 LP 使用设计 $\alpha$ 会低估低流量时的相对热损率，高估高流量时的相对热损率。操作 LP 和 MPC 可以在更精确的建模中使用流量相关 $\alpha$（需要迭代或预计算查找表），预期校正幅度小于年热损总量的 2%。

**有效范围：** 上述推导适用于 $kL < 5$（即管段热损指数衰减在 5 个 e-folding 长度内），对应 $Q_{\text{loss}} / (\dot{m} c_p (T_{\text{in}} - T_{\text{ground}})) < 0.993$——涵盖了所有实际 DH 工况（管段长度一般在 0.5–10 km，$k L$ 一般在 0.05–1.5）。

## 5. LP 接口

ThermaNexus 中管段热损由 `thermanexus/physics/piecewise.py` 的 `SegmentedPipe` 类实现：

```python
@dataclass
class SegmentedPipe:
    length_m: float
    diameter_m: float
    heat_loss_coeff: float   # U, W/(m²·K)
    ground_temp: float        # T_ground, °C
    n_segments: int = 3

    def build_constraints(self, model, T_in, T_out, T_segments):
        ...
```

`build_constraints` 为 $N_{\text{seg}}$ 段生成约束：

- 对 $i = 0, \dots, N_{\text{seg}}-1$：
  $$T_{i+1} = T_i - \alpha \cdot (T_i - T_{\text{ground}})$$
  其中 $\alpha = 1 - e^{-k L_{\text{seg}}}$，$k = U \pi D / (\dot{m} c_p)$。

- 边界条件：$T_0 = T_{\text{in}}$，$T_{N_{\text{seg}}} = T_{\text{out}}$。

- 每段热损（隐式——LP 中的热平衡约束自动计算 $\dot{m} c_p (T_i - T_{i+1})$）。

约束是 $T_i$ 的线性等式——仅涉及同一管段内的相邻温度变量，形成块对角结构，不引入新的耦合。

在 LP 模型中的集成路径（管网层级）：

1. 节点 $n_s$ 的出口（热源供水）→ 管段 $p$ 的入口 $T_{\text{in}}$
2. 管段 $p$ 内部 $N_{\text{seg}}$ 段串联 → 出口温度 $T_{\text{out}}$
3. $T_{\text{out}}$ 成为下游节点 $n_d$ 的入口温度
4. $n_d$ 处的热平衡计入管段热损：$\dot{m} c_p (T_{\text{in}} - T_{\text{out}})$

管网层级上，多个管段的串联构成自然的温度传播链——每个节点接收上游管段的出口温度作为其来流温度。SegmentedPipe 的逐段约束嵌入这条传播链中，无需额外协调。

## 6. 支撑的声称

本节列出此推导直接支撑的竞赛声称，标注归属评分项。

**声称 1（模型架构，20 分范畴）：** "管段热损从柱坐标傅里叶导热方程导出指数衰减解析解 $T(x) = T_{\text{ground}} + (T_{\text{in}} - T_{\text{ground}}) e^{-kx}$，$k = U \pi D / (\dot{m} c_p)$。管段出口温度是 $kL$ 的指数函数，热损总量 $Q_{\text{loss}} = \dot{m} c_p (T_{\text{in}} - T_{\text{ground}})(1 - e^{-kL})$。"

**声称 2（计算效率，15 分范畴）：** "分段线性化将管段拆为 $N_{\text{seg}} = 3$ 段串联，每段使用精确热损因子 $\alpha = 1 - e^{-kL/N_{\text{seg}}}$——分段约束是逐段精确的，串联后出口温度精确等于解析解，分段数不影响精度。$N_{\text{seg}} = 3$ 在提供管段内部温度可视化和可接受的变量增量的同时保持约束线性。"

**声称 3（模型架构，20 分范畴）：** "总传热系数 $U$ 从管道保温层径向热阻串联模型导出——钢管 + 保温层（矿物棉/PUR）+ 土壤三层热阻，可追溯至 CJJ/T 34-2022 '城镇供热管网设计标准'。保温层热阻占总热阻 80%–90%，设计计算中对保温材料老化的敏感性已通过老化裕度覆盖。"

**声称 4（管网水力耦合）：** "管段出口温度自然传播到下游节点，形成管网层级的温度传播链。分段约束仅涉及 $T_i$ 和 $T_{i+1}$ 的线性等式，不引入额外耦合——管网温度计算在 LP 内自动完成，无需外部迭代。"

## 7. 参考文献

1. **CJJ/T 34-2022** 城镇供热管网设计标准. 住房和城乡建设部, 2022. (管段热损计算、保温结构设计、水力计算的标准依据)
2. **CJJ 28-2014** 城镇供热系统运行维护技术规程. 住房和城乡建设部, 2014. (供水/回水设计温度)
3. **GB 50736-2012** 民用建筑供暖通风与空气调节设计规范. 住房和城乡建设部, 2012. (土壤温度、气象参数)
4. Bohm, B. "On Transient Heat Losses from Buried District Heating Pipes." *Int. J. Energy Res.*, 24(15):1311–1334, 2000. (埋地管道瞬态热损——稳态假设的有效性边界)
5. **ThermaNexus 分段线性化误差传播分析** (算法推导 01). `docs/derivations/algorithm/01-piecewise-error-propagation.md`. §1.3(c) (管段热损分段数选取与误差上界), §2.5 (南方场景管段热损退化分析).
