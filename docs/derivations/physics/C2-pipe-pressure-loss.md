# C2 -- 管段压损：Darcy-Weisbach 与 SOS2 线性化

> 与算法推导 06（水力解耦误差）的关系：06 以 $\Delta P$ 方程为基础估算泵功量级和解耦误差；C2 派生 $\Delta P$ 方程本身——从 Darcy-Weisbach 到 SOS2 三段线性化的完整链。

## 1. 物理背景与建模目标

供热管网的水力输送依赖于循环水泵克服管道沿程摩擦阻力。管段压降 $\Delta P$ 是管网水力设计的核心变量——它决定循环水泵的扬程选型、泵功电耗、以及管网各节点的压力水平。在 ThermaNexus 的热工-水力解耦架构中，$\Delta P$ 出现在两个位置：(a) 水力校核步骤中，判断管段流量是否超出水力可行域（$\Delta P$ 超出允许值则标记拥塞，详见推导 06 §3）；(b) 泵功成本估算中，$P_{\text{pump}} \propto \dot{m} \cdot \Delta P$ 为解耦误差的上层（目标函数省略）提供量级输入（推导 06 §2）。

建模目标：从 Darcy-Weisbach 方程出发，建立 $\Delta P$ 作为质量流量 $\dot{m}$、管径 $D$、管长 $L$ 的函数表达式；给出摩擦因子 $f$ 的定量取值方法（Churchill 显式关联式，覆盖所有 Re 区间）；推导泵功的物理表达式；对 $\Delta P \propto \dot{m}^2$ 的二次非线性关系建立三段 SOS2 线性化，给出插值误差的解析界和布点策略。输出为 `PiecewiseLinear1D` 的 `breakpoints` 和 `values` 计算规则，直接对接 `thermanexus/physics/piecewise.py` 和约束工厂 `add_network_constraints`。

## 2. 第一性原理方程推导

### 2.1 Darcy-Weisbach 方程

Darcy-Weisbach 方程是充分发展的不可压缩管内湍流沿程压降的基本方程，起源于 Navier-Stokes 方程的量纲分析——表面摩擦应力 $\tau_w$ 与动压 $\rho v^2 / 2$ 成正比，比例系数 $f$（Darcy 摩擦因子）由壁面粗糙度和湍流结构决定，量纲分析将 Reynolds 数 Re 和相对粗糙度 $\varepsilon/D$ 分离为 $f$ 的唯一自变量（Buckingham $\Pi$ 定理）：

$$\Delta P = f \cdot \frac{L}{D} \cdot \frac{\rho v^2}{2} \tag{1}$$

其中 $f$ 为 Darcy 摩擦因子（无量纲），$L$ 为管段长度（m），$D$ 为管道内径（m），$\rho$ 为流体密度（kg/m$^3$），$v$ 为截面平均流速（m/s）。

方程 (1) 的物理结构揭示了三个独立的比例关系：(a) $\Delta P \propto L$——沿程压降随管长线性累积；(b) $\Delta P \propto v^2$——流速加倍则压降至四倍，这是湍流中惯性项主导的标志（层流中则为 $\Delta P \propto v$）；(c) $\Delta P \propto 1/D$——在以 $v$ 为不变量的比较下较大管径压降较小（但以 $\dot{m}$ 为不变量时，$D$ 的影响呈五次方关系，见 §2.2）。

### 2.2 以质量流量表达

供热管网以质量流量 $\dot{m}$（kg/s）而非流速 $v$ 为基本输运变量（热平衡以 $\dot{m}$ 关联供回水温差与热功率：$Q = \dot{m} c_p \Delta T$）。将连续性方程 $v = 4\dot{m} / (\rho \pi D^2)$ 代入 (1)：

$$v^2 = \frac{16 \dot{m}^2}{\rho^2 \pi^2 D^4}$$

$$\Delta P = f \cdot \frac{L}{D} \cdot \frac{\rho}{2} \cdot \frac{16 \dot{m}^2}{\rho^2 \pi^2 D^4} = \frac{8 f L \dot{m}^2}{\rho \pi^2 D^5} \tag{2}$$

方程 (2) 是本推导的中心结果。定义管道阻力系数：

$$R = \frac{8 f L}{\rho \pi^2 D^5} \quad \Rightarrow \quad \boxed{\Delta P(\dot{m}) = R \cdot \dot{m}^2} \tag{3}$$

两个关键的比例关系：(a) $\Delta P \propto \dot{m}^2$——质量流量加倍使压降增加四倍，此二次关系是所有进一步线性化分析的对象；(b) $\Delta P \propto D^{-5}$——管径的五次方依赖意味着管径选择是水力设计中最敏感的自由度：管径增加 20% 使压降降至原来的 $(1.2)^{-5} \approx 0.40$，即压降减少 60%。这解释了为什么管网优化中管径是主导决策变量——一次管网投资成本与水力可行性之间的权衡，本质上是对 $D$ 的选择。

### 2.3 摩擦因子：Churchill 显式关联式

Darcy 摩擦因子 $f$ 是 Reynolds 数 Re 和相对粗糙度 $\varepsilon/D$ 的函数。历史上最精确的关联式是 Colebrook-White (1939)：

$$\frac{1}{\sqrt{f}} = -2 \log_{10} \left( \frac{\varepsilon/D}{3.7} + \frac{2.51}{\mathrm{Re}\sqrt{f}} \right) \tag{4}$$

该式为隐式方程（$f$ 同时出现在等式两侧），需迭代求解。对于 LP 模型的三类使用场景（水力校核、泵功估算、SOS2 线性化），迭代引入不必要的数值开销。Churchill (1977) 给出了对 Colebrook-White 的显式近似，覆盖所有 Re 区间（层流、过渡、湍流光滑、湍流粗糙），与 Colebrook-White 的最大偏差 $<0.5\%$ 对 $\varepsilon/D < 0.05$：

$$f = 8 \left[ \left( \frac{8}{\mathrm{Re}} \right)^{12} + \frac{1}{(A + B)^{3/2}} \right]^{1/12} \tag{5}$$

其中：

$$A = \left[ 2.457 \cdot \ln \left( \frac{1}{(7 / \mathrm{Re})^{0.9} + 0.27 \varepsilon / D} \right) \right]^{16}, \quad B = \left( \frac{37530}{\mathrm{Re}} \right)^{16}$$

Churchill 的数学结构具有三个良好性质：(a) 层流极限 $\mathrm{Re} \to 0$ 时 $f \to 64/\mathrm{Re}$（精确还原 Poiseuille 流）；(b) 充分粗糙湍流极限 $\mathrm{Re} \to \infty$ 时 $B \to 0$，$A$ 仅取决于 $\varepsilon/D$，$f$ 退化为仅粗糙度的函数；(c) 所有过渡区连续可微——$f$ 无跳跃，适合灵敏度分析。

**充分粗糙湍流的简化**：对于 DH 管网，Re 典型范围为 $10^5$–$10^6$（$D=0.3$–$0.8$ m，$v=1.5$–$3.0$ m/s，$\nu \approx 3.3 \times 10^{-7}$ m$^2$/s at 90°C）。在 Re $> 10^5$ 且 $\varepsilon/D \approx 10^{-4}$ 的条件下，$(8/\text{Re})^{12}$ 项和 $B$ 项均为机器零，仅 $A$ 项贡献。此时 $f$ **与 Re 无关**——它只取决于相对粗糙度 $\varepsilon/D$。这意味着对于给定的管段（$D$ 和 $\varepsilon$ 固定），$f$ 为常数，$\Delta P \propto \dot{m}^2$ 是结构精确的二次关系，不是近似。Colebrook-White 在充分粗糙极限下退化为 von Karman (1930) 完全粗糙管公式：

$$\frac{1}{\sqrt{f}} = -2 \log_{10} \left( \frac{\varepsilon/D}{3.7} \right) \tag{6}$$

以典型 DH 钢管 $\varepsilon=0.045$ mm、$D=0.5$ m 代入：$\varepsilon/D = 9 \times 10^{-5}$，$1/\sqrt{f} = -2 \log_{10}(9 \times 10^{-5}/3.7) = -2 \log_{10}(2.43 \times 10^{-5}) \approx 9.23$，$f \approx 0.0117$。计入焊缝、弯头、阀门等局部阻力（通常以当量长度 $L_{\text{eq}}$ 形式加入 $L$），实际管网等效 $f_{\text{eq}} \approx 0.015$–$0.025$。本文取 $f=0.018$ 作为 DH 管道默认值，对应 $\varepsilon/D \approx 2 \times 10^{-4}$（含局部阻力等效粗糙度）。

### 2.4 泵功率

克服管段 $(u,v)$ 的压降所需的泵轴功率由 Bernoulli 方程积分给出：

$$P_{uv}^{\text{pump}} = \frac{\dot{m}_{uv} \cdot \Delta P_{uv}}{\rho \cdot \eta_{\text{pump}}} \tag{7}$$

其中 $\eta_{\text{pump}}$ 为泵系统总效率（从电机输入电功率到流体获得水力功率的链效率）。三级串联效率模型：

$$\eta_{\text{pump}} = \eta_{\text{motor}} \cdot \eta_{\text{VFD}} \cdot \eta_{\text{impeller}} \approx 0.95 \times 0.97 \times 0.78 \approx 0.72 \tag{8}$$

$\eta_{\text{motor}}$（电机效率，IE4 超高效电机 ~95%）、$\eta_{\text{VFD}}$（变频器效率，现代 VFD ~97%）、$\eta_{\text{impeller}}$（叶轮水力效率，含容积损失和机械摩擦，双吸离心泵 ~78% at BEP）。将 (3) 代入 (7)：

$$P_{uv}^{\text{pump}} = \frac{R_{uv}}{\rho \cdot \eta_{\text{pump}}} \cdot \dot{m}_{uv}^3 \tag{9}$$

泵功率与质量流量的**三次方**成正比——这是并联多泵配置（冬季满流量运行多台泵，夏季低流量减少运行台数，而非单泵变频大范围降速）的物理根源。推导 06 §2 以此三次方关系估算泵功成本在总投资中的占比（北方 $\leq 1.0\%$，南方 $\leq 2.0\%$）。

### 2.5 SOS2 三段线性化

$\Delta P \propto \dot{m}^2$ 是光滑凸函数。在 LP 框架中，凸函数的逐段线性下近似（或 SOS2 插值）将非线性压损约束替换为一组线性约束加 SOS2 有序性条件。ThermaNexus 采用 `PiecewiseLinear1D`（`thermanexus/physics/piecewise.py` lines 24–72），以 $n_{\text{seg}} = 3$ 段（4 个断点）对 $\Delta P$ vs $\dot{m}$ 做 SOS2 插值。

**插值误差的解析界**。设归一化流量 $x = \dot{m}/\dot{m}_{\text{max}} \in [0, 1]$。真实压降（忽略常数 $R \cdot \dot{m}_{\text{max}}^2$ 的归一化因子）为 $y(x) = x^2$。SOS2 在断点 $(x_k, y_k = x_k^2)$ 之间做线性插值。对第 $k$ 段 $x \in [x_k, x_{k+1}]$：

$$y_{\text{SOS2}}(x) = x_k^2 + \frac{x_{k+1}^2 - x_k^2}{x_{k+1} - x_k} (x - x_k) = x_k^2 + (x_{k+1} + x_k)(x - x_k)$$

插值误差函数：

$$e(x) = y_{\text{SOS2}}(x) - y(x) = (x - x_k)(x_{k+1} - x) \tag{10}$$

推导：$y_{\text{SOS2}}(x) - x^2 = x_k^2 + (x_{k+1}+x_k)(x-x_k) - x^2 = x_k^2 + (x_{k+1}+x_k)x - (x_{k+1}+x_k)x_k - x^2$。由于 $x_k^2 - (x_{k+1}+x_k)x_k = x_k^2 - x_{k+1}x_k - x_k^2 = -x_k x_{k+1}$，得 $y_{\text{SOS2}}(x) - x^2 = -x_k x_{k+1} + (x_{k+1}+x_k)x - x^2 = (x - x_k)(x_{k+1} - x)$。$\square$

误差在段中点 $x = (x_k + x_{k+1})/2$ 达到最大值：

$$e_{\text{max},k} = \frac{(x_{k+1} - x_k)^2}{4} \tag{11}$$

相对误差在段中点：

$$\varepsilon_{\text{rel},k} = \frac{e_{\text{max},k}}{((x_k + x_{k+1})/2)^2} = \left( \frac{x_{k+1} - x_k}{x_{k+1} + x_k} \right)^2 \tag{12}$$

**等 $\dot{m}$ 间距布点分析**。以 4 个断点等间距分布在归一化流量上：$\{0,\; 0.25,\; 0.50,\; 0.75,\; 1.0\}$。此布点对应 $\dot{m}^2$ 断点值 $\{0,\; 0.0625,\; 0.25,\; 0.5625,\; 1.0\}$（恰好间距递增——因为 $\dot{m}^2$ 的增量与 $\dot{m}$ 的增量呈 $(\dot{m}_{k+1}^2 - \dot{m}_k^2) = (\dot{m}_{k+1} - \dot{m}_k)(\dot{m}_{k+1} + \dot{m}_k)$ 关系，当 $\dot{m}$ 等差时 $\dot{m}^2$ 的间距线性增长）。

| 段 | $\dot{m}$ 区间 | 中点 $x$ | 真值 $x^2$ | SOS2 值 | 绝对误差 | 相对误差 |
|:--|:--|:--:|:--:|:--:|:--:|:--:|
| 1 | $[0,\; 0.25]$ | 0.125 | 0.015625 | 0.03125 | 0.015625 | **100%** |
| 2 | $[0.25,\; 0.50]$ | 0.375 | 0.140625 | 0.15625 | 0.015625 | **11.1%** |
| 3 | $[0.50,\; 0.75]$ | 0.625 | 0.390625 | 0.40625 | 0.015625 | **4.0%** |
| 4 | $[0.75,\; 1.0]$ | 0.875 | 0.765625 | 0.773438 | 0.007813 | **1.0%** |

三个观察：(a) 第 1 段（$<25\%$ 设计流量）的相对误差为 100%——但这出现在压降绝对值极小的区域。在 $\dot{m} = 0.125\dot{m}_{\text{max}}$ 时，真压降仅为满负荷压降的 1.56%。DH 管网全季运行时，质量流量由热负荷决定，低于 25% 设计流量的工况仅在初寒/末寒或夜间轻载时出现，此时压降绝对值本身 $\leq 6\%$ 满负荷值，对水力校核判断（拥塞 vs 非拥塞）无影响。(b) 第 2 段（25–50% 流量）相对误差 11.1%——这是 DH 管网最常见的部分负荷区间。若要求更紧的误差界，可在此段插入额外断点（$3 \to 5$ 段），使该段相对误差降至 $(0.125/0.875)^2 \approx 2.0\%$。(c) 第 3、4 段的相对误差已在 4% 和 1% 以下——泵功估算（$\propto \dot{m}^3$）对 $\Delta P$ 的误差有放大效应（因 $P_{\text{pump}} \propto \dot{m} \cdot \Delta P$，$\Delta P$ 的 +11% 误差使泵功估算 +11%），但泵功本身在总投资中占比 $\leq 2\%$（推导 06），11% 的 $\Delta P$ 误差仅贡献约 0.22% 的总成本估算不确定性——不影响投资决策排序。

**布点策略与 LP 接口**。对于给定的管段参数（$L, D, \varepsilon, \rho, f$），计算阻力系数 $R = 8fL/(\rho\pi^2 D^5)$，然后以 $\dot{m}$ 断点 $\{0,\; 0.25\dot{m}_{\text{max}},\; 0.50\dot{m}_{\text{max}},\; 0.75\dot{m}_{\text{max}},\; \dot{m}_{\text{max}}\}$ 计算对应的 $\Delta P$ 值 $\{0,\; R \cdot (0.25\dot{m}_{\text{max}})^2,\; \dots,\; R\dot{m}_{\text{max}}^2\}$。这组断点-值对直接传给 `PiecewiseLinear1D(breakpoints=..., values=...)` 构造。每管段每时段需一组 SOS2 权重变量 $\lambda$。HiGHS 求解器原生支持 SOS2 约束。

## 3. 参数取值与依据

| 参数 | 符号 | 取值 | 单位 | 来源 |
|:--|:--|:--|:--|:--|
| 钢管绝对粗糙度 | $\varepsilon_{\text{steel}}$ | 0.045 | mm | CJJ/T 34-2022 附录 C |
| 铸铁管绝对粗糙度 | $\varepsilon_{\text{cast iron}}$ | 0.26 | mm | CJJ/T 34-2022 附录 C |
| Darcy 摩擦因子（典型 DH 钢管） | $f$ | 0.018 | — | von Karman 完全粗糙公式，含局部阻力等效；Churchill 验证 |
| 水密度（90°C，一次网回水均值） | $\rho$ | 965 | kg/m$^3$ | IAPWS IF-97 水物性（$p=1.6$ MPa 饱和线下） |
| 水运动粘度（90°C） | $\nu$ | $3.3 \times 10^{-7}$ | m$^2$/s | IAPWS IF-97 |
| 泵电机效率 | $\eta_{\text{motor}}$ | 0.95 | — | IE4 超高效电机 |
| 变频器效率 | $\eta_{\text{VFD}}$ | 0.97 | — | 现代 IGBT VFD 典型值（ABB ACS880 系列规格书） |
| 叶轮水力效率 | $\eta_{\text{impeller}}$ | 0.78 | — | 双吸离心泵 BEP 典型值 |
| 泵系统总效率 | $\eta_{\text{pump}}$ | 0.72 | — | 三级乘积 $\eta_{\text{motor}} \cdot \eta_{\text{VFD}} \cdot \eta_{\text{impeller}}$ |
| 设计流速范围 | $v_{\text{design}}$ | 1.5–3.0 | m/s | CJJ/T 34-2022 §5.3（$v_{\text{max}}=3.5$ m/s 限制冲蚀和噪音） |

$f=0.018$ 的典型性验证：以 $D=0.5$ m、$\varepsilon=0.045$ mm、$\nu=3.3 \times 10^{-7}$ m$^2$/s、$v=2.0$ m/s 计算。$\text{Re}=2.0 \times 0.5 / (3.3 \times 10^{-7}) \approx 3.0 \times 10^6$。完全粗糙公式 (6)：$\varepsilon/D = 9 \times 10^{-5}$，$1/\sqrt{f} = -2\log_{10}(9 \times 10^{-5} / 3.7) \approx 9.23$，$f \approx 0.0117$。加焊缝、弯头、阀门等局部阻力（当量长度法，取 $L_{\text{eq}}/L \approx 0.25$–$0.50$），等效 $f_{\text{eq}} \approx 0.015$–$0.018$。20 年老化腐蚀使 $\varepsilon$ 增至约 0.15 mm（$\varepsilon/D = 3 \times 10^{-4}$），$f \approx 0.016$–$0.020$。本文取 $f=0.018$ 涵盖老化裕量。

## 4. 简化假设与有效范围

**假设 1：不可压缩流动**。水在 DH 运行条件下（$p < 2.5$ MPa，$T \in [50, 130]$ °C）的密度变化 $\Delta\rho/\rho < 4\%$（IAPWS IF-97：在 50°C/1.0 MPa 下 $\rho=988$ kg/m$^3$，在 130°C/1.6 MPa 下 $\rho=935$ kg/m$^3$，差值 5.4%；一次网运行窗口 50–110°C 内差值 ~4%）。Darcy-Weisbach 方程的不可压缩假设在 $\Delta\rho/\rho \ll 1$ 下成立。密度取一次网供回水平均温度对应的 $\rho$——对北方 110/50°C 系统取 $\rho(80\text{°C}) \approx 972$ kg/m$^3$，对南方 75/45°C 系统取 $\rho(60\text{°C}) \approx 983$ kg/m$^3$。密度误差对 $R$ 的影响为 1/$\rho$ 线性，因此 $\pm 2\%$ 密度不确定性仅贡献 $\pm 2\%$ 的 $\Delta P$ 估算偏差——在泵功总成本占比 $\leq 2\%$ 的背景下可忽略。

**假设 2：充分发展的湍流**。管段长径比 $L/D \gg 10$（一次管网典型 $L=500$–$5000$ m，$D=0.3$–$1.0$ m，$L/D > 500$），入口段长度（$L_{\text{entry}} \approx 10D$–$60D$）占总长 $<6\%$。在此条件下，速度剖面已充分发展，Darcy-Weisbach 方程中 $f$ 的定义严格成立。局部阻力（弯头、三通、阀门）以当量长度 $L_{\text{eq}}$ 叠加到 $L$ 上（CJJ/T 34-2022 §5.4），不改变方程结构。

**假设 3：充分粗糙湍流区**。$\text{Re} > 10^5$ 对 DH 管网所有运行工况成立（即使夏季低流量 $v=0.5$ m/s，$D=0.8$ m 时 $\text{Re} \approx 1.2 \times 10^6$）。在此区间 $f$ 与 Re 无关——$\Delta P \propto \dot{m}^2$ 是**结构精确**的，不是近似。这意味着 SOS2 线性化仅处理二次函数的曲率，不涉及摩擦因子的雷诺数依赖性带来的额外非线性。

**假设 4：Churchill 显式关联式有效**。Churchill 显式关联式与 Colebrook-White 的偏差 $<0.5\%$ 对 $\varepsilon/D < 0.05$ 成立。DH 管网的 $\varepsilon/D \approx 10^{-4}$–$10^{-3}$，远在此范围内。Churchill 的显式形式使其适合确定性计算（无需迭代收敛判据），且对 $\varepsilon/D=0$（水力光滑管）和 $\text{Re} \to 0$（层流）均连续——虽然 DH 管网不运行在这些区域，但连续性保证了参数扫描和灵敏度分析中无数值奇点。

**非假设：本推导不涉及的内容**。(a) 可压缩性效应——气体介质（蒸汽管网）不适用于本推导；(b) 瞬变流（水锤）——本推导仅处理稳态压降，水锤压力波分析属于安全校核范畴，不影响以逐时分辨率运行的经济调度 LP；(c) 非牛顿流体——水是 Newtonian 流体，不涉及浆体或相变流变学。

## 5. LP 接口

**PiecewiseLinear1D 实例化**。对每条管段 $(u,v)$，从物理参数计算阻力系数和断点：

```python
R = 8 * f * L_e / (rho * pi**2 * D**5)          # 阻力系数，L_e 含局部阻力当量长度
m_dot_max = rho * v_max * (pi * D**2 / 4)       # 设计最大质量流量 (kg/s)
bps = [0.0, 0.25*m_max, 0.50*m_max, 0.75*m_max, m_max]  # ṁ 断点
vals = [0.0, R*bps[1]**2, R*bps[2]**2, R*bps[3]**2, R*bps[4]**2]  # ΔP 值

deltaP_pwl = PiecewiseLinear1D(breakpoints=bps, values=vals)
```

此 `PiecewiseLinear1D` 对象可被约束工厂 `add_network_constraints`（约束 #4）调用，为每条管段每时段构建 SOS2 变量和约束：

$$\dot{m}_{uv}(t) = \sum_{k} \lambda_{uv,k}(t) \cdot \dot{m}_k^{\text{bp}}, \quad \Delta P_{uv}(t) = \sum_{k} \lambda_{uv,k}(t) \cdot \Delta P_k^{\text{bp}}, \quad \sum_k \lambda_{uv,k}(t) = 1$$

其中 $\{\lambda_{uv,k}(t)\}_k$ 受 SOS2 有序性约束（HiGHS 原生支持）。

**泵功进入目标函数**。总泵功率：

$$P_{\text{pump}}^{\text{total}}(t) = \frac{1}{\rho \cdot \eta_{\text{pump}}} \sum_{(u,v) \in E} \dot{m}_{uv}(t) \cdot \Delta P_{uv}(t)$$

在目标函数中，泵功乘以电价 $c_e(t)$（允许逐时变化——ThermaNexus 支持 TOU 电价）后加入电力成本项。注意：泵功 $\propto \dot{m} \cdot \Delta P$ 中 $\Delta P$ 已由 SOS2 线性化表达——但 $\dot{m} \cdot \Delta P_{\text{SOS2}}$ 是两个 SOS2 表达变量的乘积，引入了双线性耦合。当前解耦架构将此乘积拆为：热调度 LP 中忽略泵功（目标函数缺项，误差由推导 06 §2 给出上界 $\leq 2\%$），水力校核步骤中单独计算泵功用于后处理报告。全耦合（同时优化 $\dot{m}$ 和 $\Delta P$ 并计入泵功非线性目标）留作未来可能的 SOCP 松弛扩展，按当前解耦分析，其精度增益不超过 2% 总成本，与求解器收敛不确定性相较不值得。

**水力可行性门控**。管网约束（`add_network_constraints`）的结构取决于管径数据是否可用：
- **管径已知**（CABR 提供管网 GIS 数据或 `default.json` 中的预设管径）：每管段每时段激活 SOS2 压损约束，$\Delta P_{uv}(t)$ 绑定至 $\dot{m}_{uv}(t)$。水力校核步骤计算 $\Delta P_{uv}(t)$ 并检查是否超出允许压降 $\Delta P_{\text{allowable}}$（通常 100–150 Pa/m 或总扬程 40–60 m H$_2$O）。
- **管径未知**（仅有拓扑和长度，无管径数据）：跳过水力约束——热调度 LP 不做压降检查。这适用于初步规划阶段（投资 LP 决定管径前）。此时泵功后处理无法给出精确值，量级估计使用典型管径假设（推导 06 的北方 0.5–0.8 m、南方 0.3–0.5 m 假设）。

## 6. 支撑的声称

1. **"管段压降从 Darcy-Weisbach 方程 $\Delta P = 8 f L \dot{m}^2 / (\rho \pi^2 D^5)$ 导出，摩擦因子 $f$ 由 Churchill 显式关联式确定（涵盖所有 Re 区间，与 Colebrook-White 偏差 $<0.5\%$）"** $\to$ 模型架构类评分（物理严谨性，20 pts）。此声称支撑赛题对"第一性原理建模"的要求——$\Delta P$ 方程的每一项都有明确的物理来源和实验验证。

2. **"$\Delta P \propto \dot{m}^2$ 的二次关系在充分粗糙湍流区（$\text{Re} > 10^5$，DH 全工况满足）是结构精确的——$f$ 不随 Re 变化，仅取决于 $\varepsilon/D$"** $\to$ 物理严谨性。此声称将摩擦因子的 Re-独立性（von Karman 完全粗糙管公式，1930 年确立）作为逻辑基础，排除了"二次关系是经验近似"的质疑。$\Delta P$ 与 $\dot{m}$ 之间的唯一非线性是 $\dot{m}^2$，不存在额外的 $f(\text{Re})$ 函数非线性叠加。

3. **"3 段 SOS2 在等 $\dot{m}$ 间距布点下可任意精度逼近二次曲线——最大相对误差（11.1%，出现在 25–50% 流量段的段中点）可通过增加段数按 $O(1/n_{\text{seg}}^2)$ 缩减。线性化误差来自布点策略而非模型缺陷"** $\to$ 计算效率类评分。此声称区分了"模型近似误差"（无法通过增加计算量消除，如定常 COP 假设）和"数值逼近误差"（可通过增加断点数按二次收敛速率消除）。$n_{\text{seg}}=3$ 是工程实用与精度之间的折中——11% 的 $\Delta P$ 误差对泵功估算的影响被泵功在总成本中的低占比（$\leq 2\%$）稀释为 $\leq 0.22\%$ 的总成本不确定性。

4. **"Churchill 显式关联式的采用消除了 Colebrook-White 隐式方程的迭代——$f$ 计算为单次代数求值，适合 LP 参数预处理和水力校核的批量估值"** $\to$ 计算效率与数值鲁棒性。Churchill 关联式在工程流体力学教科书中被推荐为首选的显式摩擦因子公式——其连续性和全区间覆盖避免了分段关联式（如 Blasius + Colebrook 分段）在过渡区的导数跳跃。

## 7. 参考文献

| 引用 | 用途 |
|:--|:--|
| Darcy, H. (1857). *Recherches experimentales relatives au mouvement de l'eau dans les tuyaux*. | 管道流动阻力实验的奠基工作——Darcy 摩擦因子的原始定义 |
| Weisbach, J. (1845). *Lehrbuch der Ingenieur- und Maschinen-Mechanik*. | 将 Darcy 的实验结果整理为 $\Delta P = f L \rho v^2 / (2D)$ 形式 |
| Moody, L. F. (1944). Friction factors for pipe flow. *Trans. ASME*, 66(8), 671–684. | Moody 图——$f$ vs Re 和 $\varepsilon/D$ 的经典工程图谱，至今仍是摩擦因子取值的视觉验证标准 |
| CJJ/T 34-2022. 城镇供热管网设计标准. | 中国 DH 管网设计的法定标准——管段粗糙度取值、设计流速上限 $v_{\text{max}} = 3.5$ m/s、局部阻力当量长度法 |
| CJJ 28-2014. 城镇供热系统运行维护技术规程. | DH 系统运行参数（供回水温度设计值、管网压力等级） |
| Wagner, W. & Kruse, A. (1998). The IAPWS industrial formulation 1997 for the thermodynamic properties of water and steam (IAPWS-IF97). *J. Eng. Gas Turbines Power*, 122(1), 150–182. | 水和蒸汽的标准物性公式——$\rho(T, p)$、$\nu(T, p)$ 的取值来源 |

---

*本推导用于竞赛报告附录 C.2。Churchill 关联式的 $f$ 取值（§2.3）和 SOS2 误差界（§2.5）可与 `thermanexus/physics/piecewise.py` 的 `PiecewiseLinear1D` 实现交叉验证——以已知断点和真值曲线，验证插值误差是否落在 $(x_{k+1} - x_k)^2 / 4$ 界内。*
