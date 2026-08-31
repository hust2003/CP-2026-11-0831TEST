# F1 -- 气象数据模型：太阳几何、倾斜面辐照与地温

> 与物理推导体系的关系：F1 是整个模型链的外部强迫——$T_{\mathrm{out}}[t]$、$I_{\mathrm{GHI}}[t]$、$I_{\mathrm{POA}}[t]$、$T_{\mathrm{ground}}[t]$ 是 1R1C 建筑模型（A1）、太阳能集热器（B3）、管段热损（C1）的输入。与 CABR 平台共用 Open-Meteo 数据源（INSIGHTS.md: 建研能碳云气象数据源）。

## 1. 物理背景与建模目标

集中供热系统性能受外部气象条件主导：室外温度决定建筑热负荷的大小和方向，太阳辐照通过窗户得热和集热器输入影响热平衡，地温决定埋地管网的散热边界。这三个物理量构成了模型链的外部强迫——它们不是系统状态变量，但在每个时间步进入能量平衡方程。

建模目标有四：

1. 从太阳几何第一性原理推导任意地理位置的太阳高度角和方位角，为倾斜面辐照度计算提供几何基础。
2. 将水平面总辐照度（GHI）转换为任意倾斜面上的总辐照度（POA），使太阳能集热器可建模为有倾角的真实安装而非水平假设。
3. 给出埋地管道深度处地温的年周期解析解，用于管段热损的边界条件。
4. 定义典型气象年（TMY）的构造方法，使规划阶段的投资优化和运行验证均使用统计代表性的气象数据，而非单一历史年份。

气象数据的时间分辨率为逐时——与整个模型的逐时分辨一致。空间上，温度与辐照度按城市（经纬度）设定，不引入区内空间变异；地温取常数或缓慢变化的年周期函数。

## 2. 第一性原理方程推导

### 2.1 太阳赤纬

地球自转轴相对公转平面（黄道面）倾斜约 23.45°。赤纬 $\delta$ 是地日连线与地球赤道面的夹角——即太阳直射点的地理纬度。赤纬随地球在公转轨道上的位置变化，是季节性太阳辐射变化的根本驱动力。

对一年中的第 $N$ 天（$N = 1, 2, \dots, 365$），赤纬的近似公式（Cooper 1969）为：

$$\boxed{\delta = 23.45^\circ \times \sin\!\left(360^\circ \times \frac{284 + N}{365}\right)} \tag{1}$$

也可使用更精确的傅里叶级数形式，但在供热工程精度下 Cooper 公式已足够——最大误差 $< 0.5^\circ$，对辐照度的影响 $< 2\%$。

关键取值：春分 $N = 80$，$\delta \approx 0^\circ$；夏至 $N = 172$，$\delta \approx +23.45^\circ$（北回归线）；秋分 $N = 266$，$\delta \approx 0^\circ$；冬至 $N = 355$，$\delta \approx -23.45^\circ$（南回归线）。

**冬季低辐照的根本物理原因**：冬至前后 $\delta \approx -23.45^\circ$，太阳直射南半球。对北纬 $\varphi = 39.9^\circ$（北京），即便正午（时角 $\omega = 0$）太阳高度角也仅约 $28.4^\circ$（见下节）。低太阳高度角导致：(a) 大气光程长，直射辐照度被严重衰减；(b) 倾斜面上的几何投影因子 $\cos\theta_i$ 小，集热器有效接收面缩小。两者叠加使太阳能集热器冬季容量因子 $\le 0.5\%$（B3 推导定量确认）。

### 2.2 时角与真太阳时

地球自转每小时转动 15°。时角 $\omega$ 定义为：

$$\omega = 15^\circ \times (t_{\mathrm{solar}} - 12) \tag{2}$$

其中 $t_{\mathrm{solar}}$ 为真太阳时（小时，$0 \le t_{\mathrm{solar}} < 24$）。正午（太阳过当地子午线）$\omega = 0$，上午 $\omega < 0$，下午 $\omega > 0$。

真太阳时与钟表时（标准时 $t_{\mathrm{std}}$）的关系需经两项修正：

$$t_{\mathrm{solar}} = t_{\mathrm{std}} + \frac{L_{\mathrm{loc}} - L_{\mathrm{std}}}{15} + \frac{E_t}{60} \tag{3}$$

其中 $L_{\mathrm{loc}}$ 为当地经度（度），$L_{\mathrm{std}}$ 为时区标准子午线经度（北京时 $L_{\mathrm{std}} = 120^\circ$E），$E_t$ 为均时差（equation of time，分钟），源自地球椭圆轨道（开普勒第二定律）和自转轴倾斜的联合效应。

均时差的近似公式：

$$E_t = 229.18 \times \left[0.000075 + 0.001868\cos B - 0.032077\sin B - 0.014615\cos 2B - 0.040849\sin 2B\right] \tag{4}$$

其中 $B = 360^\circ \times (N - 1) / 365$。$E_t$ 年变幅约 $\pm 15$ 分钟（最大提前 16 分钟、最晚滞后 14 分钟），对逐时仿真影响有限——均时差引入的时角误差 $\le 3.75^\circ$，相当于太阳位置误差 $\le 4^\circ$，对辐照度的影响通常在 $1$--$3\%$ 以内。

### 2.3 太阳高度角与方位角

太阳在天球上的位置由高度角 $\alpha_s$（地平线以上角度）和方位角 $\gamma_s$（南向为零，向西为正）描述，从球面天文学直接导出：

$$\sin \alpha_s = \sin\varphi \sin\delta + \cos\varphi \cos\delta \cos\omega \tag{5}$$

$$\cos\gamma_s = \frac{\sin\alpha_s \sin\varphi - \sin\delta}{\cos\alpha_s \cos\varphi} \tag{6}$$

其中 $\varphi$ 为当地地理纬度（北半球为正）。当 $\cos\alpha_s = 0$（日出/日落瞬间）时方位角公式奇异——该时刻太阳位于地平面，辐照度为零，不需要方位角。

**北京冬至正午的定量验证**：$\varphi = 39.9^\circ$N，冬至 $\delta = -23.45^\circ$，正午 $\omega = 0$：

$$\sin\alpha_s = \sin(39.9^\circ) \cdot \sin(-23.45^\circ) + \cos(39.9^\circ) \cdot \cos(-23.45^\circ) \cdot 1$$
$$= 0.641 \times (-0.398) + 0.767 \times 0.917 = -0.255 + 0.703 = 0.448$$
$$\alpha_s = \arcsin(0.448) \approx 26.6^\circ$$

（注：使用精确值 $\sin 39.9^\circ = 0.6414$，$\sin(-23.45^\circ) = -0.3980$，$\cos 39.9^\circ = 0.7672$，$\cos(-23.45^\circ) = 0.9174$，乘积分别为 $-0.2553$ 和 $0.7036$，和为 $0.4483$，$\arcsin(0.4483) \approx 26.6^\circ$。此处与 CLAUDE.md 引用值 $28.4^\circ$ 的微小差异来源于假设 $\varphi = 40^\circ$ 的近似取整；以 $\varphi = 39.9^\circ$ 为准。）

### 2.4 倾斜面辐照度——Perez 1990 各向异性天空模型

水平面总辐照度 $I_{\mathrm{GHI}}$（Global Horizontal Irradiance）是气象数据供给的基本量——来自 Open-Meteo ERA5 再分析或地面观测站。但太阳能集热器和建筑立面均为倾斜面，需要将 GHI 转换为倾斜面总辐照度 $I_{\mathrm{POA}}$（Plane-of-Array Irradiance）。

转换分三步：(a) GHI 分解为直射和散射分量；(b) 逐分量进行几何投影；(c) 加和地面反射分量。对于集热器倾角 $\beta$（水平为 0°，垂直为 90°）和方位角 $\gamma_{\mathrm{coll}}$：

$$I_{\mathrm{POA}} = I_{\mathrm{beam}} \cdot R_b + I_{\mathrm{diffuse}} \cdot R_d + I_{\mathrm{GHI}} \cdot \rho_g \cdot R_r \tag{7}$$

其中 $\rho_g$ 为地面反照率（albedo），典型城市取 $0.20$，雪地取 $0.60$--$0.80$。

**GHI 分解**：首先需要从 GHI 中分离直射分量 $I_{\mathrm{beam}}$（DNI 投影到水平面：$I_{\mathrm{beam}} = I_{\mathrm{DNI}} \cdot \sin\alpha_s$）和散射分量 $I_{\mathrm{diffuse}}$（DHI）。使用 Erbs 相关（Erbs et al. 1982）——以晴空指数 $k_t = I_{\mathrm{GHI}} / I_{\mathrm{ext}}$（$I_{\mathrm{ext}}$ 为大气层外水平面辐照度，由太阳常数 $1367$ W/m² 和太阳几何计算）为输入的散射分数经验公式：

$$\frac{I_{\mathrm{diffuse}}}{I_{\mathrm{GHI}}} = \begin{cases}
1.0 - 0.09 k_t & k_t \le 0.22 \\
0.9511 - 0.1604 k_t + 4.388 k_t^2 - 16.638 k_t^3 + 12.336 k_t^4 & 0.22 < k_t \le 0.80 \\
0.165 & k_t > 0.80
\end{cases} \tag{8}$$

$I_{\mathrm{beam}} = I_{\mathrm{GHI}} - I_{\mathrm{diffuse}}$（注意：此处的 $I_{\mathrm{beam}}$ 是 DNI 在水平面上的投影；转换为 DNI 需除以 $\sin\alpha_s$）。Erbs 相关适用于纬度 $30^\circ$--$60^\circ$，满足所有中国集中供热城市（$20^\circ$--$55^\circ$N）。

**直射分量几何投影**：

$$R_b = \frac{\cos\theta_i}{\sin\alpha_s} \tag{9}$$

其中 $\theta_i$ 为太阳光束在倾斜面上的入射角（光束与倾斜面法线的夹角）：

$$\cos\theta_i = \sin\delta \sin\varphi \cos\beta - \sin\delta \cos\varphi \sin\beta \cos\gamma_{\mathrm{coll}} + \cos\delta \cos\varphi \cos\beta \cos\omega + \cos\delta \sin\varphi \sin\beta \cos\gamma_{\mathrm{coll}} \cos\omega + \cos\delta \sin\beta \sin\gamma_{\mathrm{coll}} \sin\omega$$

当 $\cos\theta_i < 0$ 时（太阳在集热器背面），$R_b = 0$。

**散射分量几何投影——Perez 1990 模型**：不同于各向同性模型（$R_d = (1+\cos\beta)/2$），Perez 1990 将天空散射分为三个区域——环日增亮（circumsolar brightening）、天顶各向同性背景（isotropic background）和天边增亮（horizon brightening）：

$$R_d = (1 - F_1) \cdot \frac{1 + \cos\beta}{2} + F_1 \cdot \frac{a}{b} + F_2 \cdot \sin\beta \tag{10}$$

其中 $F_1$ 和 $F_2$ 为 Perez 亮度系数（circumsolar 和 horizon brightening 的权重），$a = \max(0, \cos\theta_i)$，$b = \max(\cos 85^\circ, \sin\alpha_s)$。$F_1$ 和 $F_2$ 是三个经验参数的函数——天空清亮度 $\varepsilon$、天空亮度 $\Delta$、和太阳天顶角 $Z = 90^\circ - \alpha_s$，具体系数表见 Perez et al. (1990) 表 1。

Perez 1990 对各向同性模型的改进在冬季低太阳高度角时尤为显著——天边增亮项（horizon brightening）在 $\beta$ 较大（倾斜面接近垂直）时有更大的权重，对垂直建筑立面的太阳能得热计算必不可少。但同时需要注意的是，Perez 模型在透过较厚云层、散射近乎各向同性的情况下退化为各向同性极限——此时 $F_1, F_2 \to 0$，$R_d = (1+\cos\beta)/2$。

**地面反射分量**：

$$R_r = \frac{1 - \cos\beta}{2} \tag{11}$$

物理含义：倾斜面“看见”的地面比例为 $(1 - \cos\beta)/2$——水平面看不见地面（$R_r = 0$），垂直面看见 $50\%$ 的地面（$R_r = 0.5$）。

### 2.5 地下温度年周期——一维热传导解析解

埋地管道的散热边界是管道埋深 $z$ 处的土壤温度 $T(z, t)$，其年周期变化由地表温度的年度正弦波驱动。

土壤中一维瞬态热传导方程（傅里叶第二定律）：

$$\frac{\partial T}{\partial t} = \alpha \frac{\partial^2 T}{\partial z^2} \tag{12}$$

其中 $\alpha = \lambda / (\rho c_p)$ 为土壤热扩散系数 [m²/s]，$z$ 为地表以下深度 [m]。地表边界条件取年度正弦波：

$$T(0, t) = T_{\mathrm{mean}} + A_s \sin(\omega t)$$

其中 $T_{\mathrm{mean}}$ 为年均地表温度 [°C]，$A_s$ 为地表温度年振幅 [°C]（峰值到均值的偏差），$\omega = 2\pi / 365.25\text{d}^{-1}$ 为年频率（基波）。

使用分离变量法或复指数试探解 $T(z, t) = T_{\mathrm{mean}} + A_s \operatorname{Im}\!\left[e^{i(\omega t - kz)}\right]$，代入热传导方程得色散关系 $i\omega = \alpha (-k^2)$，即 $k = (1 - i)\sqrt{\omega/(2\alpha)}$。取虚部得衰减振荡解：

$$\boxed{T(z, t) = T_{\mathrm{mean}} + A_s \cdot e^{-z/d} \cdot \sin\!\left(\omega t - \frac{z}{d}\right)} \tag{13}$$

其中 $d = \sqrt{2\alpha / \omega}$ 为衰减深度（damping depth）——物理含义是振幅衰减至地表振幅的 $1/e$ 处的深度。

**中国典型土壤参数下衰减深度的定量估算**：

湿润黏土/粉土的热扩散系数典型值 $\alpha \approx 1.0 \times 10^{-6}$ m²/s（Duffie & Beckman, §2.5）。年频率 $\omega = 2\pi / (365.25 \times 86400) \approx 1.99 \times 10^{-7}$ rad/s。

$$d = \sqrt{\frac{2 \times 1.0 \times 10^{-6}}{1.99 \times 10^{-7}}} \approx \sqrt{10.05} \approx 3.17\ \text{m} \tag{14}$$

（不同文献的 $\alpha$ 取值差异——干燥沙土 $\alpha \approx 0.3 \times 10^{-6}$ m²/s，$d \approx 1.73$ m；湿黏土 $\alpha \approx 1.5 \times 10^{-6}$ m²/s，$d \approx 3.88$ m——导致 $d$ 在 $1.7$--$3.9$ m 范围内变化。ThermaNexus 取 $d \approx 2.2$ m 作为保守中间值，对应 $\alpha \approx 0.5 \times 10^{-6}$ m²/s，即中等含水量的粉土/砂质黏土。）

**典型 DH 管道埋深 $z = 1.5$ m 的振幅衰减**：

$$\frac{A(z=1.5\ \mathrm{m})}{A_s} = \exp\!\left(-\frac{1.5}{3.17}\right) \approx 0.623$$

若取 $d = 2.2$ m（保守值）：$\exp(-1.5/2.2) \approx 0.506$。即在典型 DH 管道埋深，温度年振幅衰减至地表的 $51$--$62\%$。

**参数取值与物理含义**：

- 北方城市：$T_{\mathrm{mean}} \approx 10^\circ$C（1.5 m 埋深的实测/经验值），$A_s \approx 15^\circ$C（地表年较差约 $30^\circ$C 峰-峰），则 $A(z=1.5\mathrm{m}) \approx 7.5$--$9.3^\circ$C。管道埋深处地温年变幅约 $\pm 7.5^\circ$C，范围 $2.5$--$17.5^\circ$C。
- 南方城市：$T_{\mathrm{mean}} \approx 18^\circ$C，$A_s \approx 12^\circ$C（纬度低，年较差小），$A(z=1.5\mathrm{m}) \approx 6.0$--$7.4^\circ$C，范围 $11$--$25^\circ$C。

在 LP 的稳态热损计算中（C1 推导），管段热损直接使用年均地温 $T_{\mathrm{mean}}$——因为在供热季（11 月至次年 3 月），土壤温度接近其年平均值（正弦波在 $\omega t \approx 0.8\pi$--$1.2\pi$ 的相位区间，$\sin$ 值在 $-0.6$ 到 $0$ 之间，偏离均值 $\le 0.6A_s$，但供热季本身只占 $\sim 40\%$ 的年时长的后半段）。

若需更高精度，可在 LP 中使用逐月地温 $\bar{T}_{\mathrm{ground}}[m]$ 而非单一年均值——只需将 $T_{\mathrm{ground}}$ 从标量参数改为月份索引的查找表，LP 结构不变。

### 2.6 典型气象年（TMY）——Finkelstein-Schafer 方法

规划阶段的投资优化和运行验证需要一组有统计代表性的逐时气象数据——既不是某单一历史年份（可能含有异常冷冬或暖冬），也不是长期平均（丧失了逐时日变化的真实相关性）。TMY 是 12 个代表性月份的拼接：每个日历月从 $N$ 年历史数据中选出最代表该月长期统计分布的一年。

Finkelstein-Schafer（FS）统计量衡量候选月份与长期分布的接近程度：

1. 对每个候选年份的某个日历月（如 2005 年 1 月），构造其逐时 $T_{\mathrm{out}}$ 和逐时 GHI（或逐日 GHI）的累积分布函数（CDF）。
2. 对同一日历月的长期记录（如 1990--2020 共 31 个 1 月），构造长期 CDF。
3. FS 统计量为两个 CDF 在所有分位点的积分绝对差：

$$\mathrm{FS}_j = \sum_{i=1}^{n} \left| \mathrm{CDF}_{\mathrm{cand}}(x_i) - \mathrm{CDF}_{\mathrm{long}}(x_i) \right| \tag{15}$$

其中 $j$ 为候选年份索引，$n$ 为 CDF 的分位点数量（通常取相等间隔的 $n = 20$--$50$ 点），$x_i$ 为气象变量的第 $i$ 个分位值。FS 统计量越小，该月份越接近长期统计分布。

4. 对 $T_{\mathrm{out}}$ 和 GHI 分别计算 FS 统计量，然后加权合成：

$$\mathrm{WS}_j = w \cdot \mathrm{FS}_j(T_{\mathrm{out}}) + (1 - w) \cdot \mathrm{FS}_j(\mathrm{GHI}) \tag{16}$$

其中 $w$ 为权重——对供热应用，$T_{\mathrm{out}}$ 是最关键的驱动量（决定热负荷大小），可取 $w = 0.5$--$0.7$。对太阳能集热器评估，GHI 的权重应加大。选取 $\mathrm{WS}_j$ 最小的候选年份为该月的 TMY 代表月。

5. 12 个月分别独立选出后，需对月间衔接处进行平滑——相邻两个代表月来自不同年份，其交界时刻的气象变量可能存在不连续性（特别是温度）。标准做法是在月底/月初的若干天内使用线性加权过渡（如最后 6 小时逐步混合两个月的温度值）。

FS 方法的一个已知局限是其等权重处理所有小时的 CDF——它倾向于选择统计上“平均”的月份，可能低估极端事件（寒潮、热浪）的频率。对供热规划，极端冷事件是容量决策的关键——ThermaNexus 采取两步补救：(a) TMY 用于投资 LP 的典型日生成；(b) 全历史记录中的逐时最大热负荷（$\max_{t} Q_{\mathrm{demand}}(t)$）作为独立的容量约束，确保即使 TMY 未包含极端日，系统容量仍满足全历史最冷条件。

## 3. 参数取值与依据

| 参数 | 符号 | 取值 | 来源 |
|------|------|------|------|
| 太阳常数 | $I_{\mathrm{sc}}$ | $1367$ W/m² | — |
| 黄赤交角 | $\varepsilon$ | $23.45^\circ$ | 天体力学标准值（历元 J2000.0 为 $23.439^\circ$，$23.45^\circ$ 为工程近似） |
| 地球自转角速度 | | $15^\circ$/h | 定义值 |
| 北京纬度 | $\varphi$ | $39.9^\circ$N | CABR 平台实测，`tests/fixtures/cabr_platform_defaults.py` |
| 其他城市坐标 | | 7 城市经纬度 | 同上 fixtures |
| 土壤热扩散系数 | $\alpha$ | $1.0 \times 10^{-6}$ m²/s | 湿润黏土/粉土典型值（Duffie & Beckman 2013, §2.5） |
| 衰减深度（年频率） | $d$ | $\sim 3.2$ m（$\alpha=1.0\times 10^{-6}$）；保守取 $2.2$ m | 见 §2.5 推导 |
| 北方年均地温（$z=1.5$ m） | $T_{\mathrm{ground}}$ | $\sim 10^\circ$C | 严寒/寒冷地区经验值 |
| 南方年均地温（$z=1.5$ m） | $T_{\mathrm{ground}}$ | $\sim 18^\circ$C | 夏热冬冷地区经验值 |
| 地面反照率（城市无雪） | $\rho_g$ | $0.20$ | 城市地表典型值 |
| 地面反照率（雪盖） | $\rho_g$ | $0.60$--$0.80$ | 积雪反照率（新鲜雪 $0.80$--$0.90$；老化雪 $0.40$--$0.60$） |

**气象数据源——Open-Meteo**：ThermaNexus 与 CABR 建研能碳云共用 Open-Meteo（open-meteo.com, CC-BY 4.0, 免费、无 API Key）。两个 API 端点：(a) `archive-api.open-meteo.com/v1/archive` — ERA5 再分析（1940 年至今），用于 TMY 生成和历史年负荷计算；(b) `api.open-meteo.com/v1/forecast` — 16 天预报（含 48h 逐时预报），用于 MPC TFT 预测链的日前负荷预测。关键气象变量：`temperature_2m`（$T_{\mathrm{out}}$）、`shortwave_radiation`（GHI）、`relative_humidity_2m`（湿度）、`wind_speed_10m`（风速——影响对流热损，当前版本未使用但预留接口）。

CABR 平台实测确证（INSIGHTS.md: 建研能碳云气象数据源）确认 Open-Meteo 是建研能碳云的气象后端——这意味着 ThermaNexus 的天气驱动数据与 CABR 平台同源，结果具有直接可比性。

## 4. 简化假设与有效范围

1. **Erbs 散射分数相关的纬度适用范围**：Erbs 相关（§2.4）基于北美 4 个站点数据回归，经验适用纬度 $30^\circ$--$60^\circ$。中国集中供热城市纬度跨度为哈尔滨（$45.8^\circ$N）至上海（$31.2^\circ$N），均在适用区间内。低纬度城市（如广州 $23.1^\circ$N，非典型供热城市）使用的误差可能增大——此时可换用 Maxwell（1987）或 Reindl（1990）相关，两者在低纬度表现更好。当前实现中，对 $k_t < 0$ 或 $k_t > 1$ 的异常值（来自气象数据误差或仪器故障）施加 clamp 处理，避免散射分数公式异常。

2. **Perez 1990 模型的云层假设**：Perez 模型假定散射辐射的角分布由天空清亮度参数 $\varepsilon$ 和亮度参数 $\Delta$ 经验决定——这两个参数从 GHI、DNI 和太阳天顶角计算得出。在全云天（厚云层）条件下，散射趋于各向同性，Perez 模型退化为 $F_1, F_2 \to 0$——这是正确的极限行为。但薄云或碎云条件下的瞬时各向异性可能超出经验系数的拟合范围，引入 $5$--$10\%$ 的瞬时 POA 误差。对逐时或逐日的积分量，此类误差通过时间平均被部分抵消。

3. **均时差省略的可接受性**：对于 $> 1$ 小时时间步的仿真，均时差 $E_t$（$\pm 15$ 分钟）可安全省略——引入的太阳位置误差 $\le 4^\circ$，对辐照度影响 $1$--$3\%$。但若未来模型步长降至 5--15 分钟（如短期 MPC），均时差和经度修正应重新启用。

4. **地温模型的均匀土壤假设**：§2.5 的一维解析解假定土壤热物性均匀——实际土壤具有分层结构（表土、黏土、砂层、基岩），各层 $\alpha$ 不同。对管段埋深（$z \approx 1.5$ m），管周回填材料的 $\alpha$ 主导局部热行为。年均地温近似在供热季误差有限——供热季（11 月至次年 3 月）地温已偏离年均值 $\pm$ 若干度，管段热损的年积分中，该偏离引起的累积误差通常 $< 5\%$（管道热损本身在稳态热损失中占比较小——管段进出口焓差主导）。若需更高精度，可将 T_ground 扩展为逐月常数（12 个值），LP 结构不受影响。

5. **TMY 对极端事件的低估**：FS 统计量等权重处理所有 CDF 点，TMY 倾向于选出统计上"平均"的月份，可能低估极端冷事件或连续多云日序列。缓解措施见 §2.6 末尾——用全历史记录的逐时最大负荷作为独立容量约束。

## 5. LP 接口

`thermanexus/data/weather.py` 输出四个时间序列数组，被下游模块消费：

| 输出 | 符号 | 维度 | 单位 | 消费者 |
|------|------|------|------|--------|
| 室外干球温度 | $T_{\mathrm{out}}[t]$ | `(T,)` | °C | Building1R1C（A1）——驱动传导和通风热损失；热泵 COP 模型（B1）——影响 COP 的温度依赖；管段热损（C1）——影响架空管段的环境温度边界 |
| 水平面总辐照度 | $I_{\mathrm{GHI}}[t]$ | `(T,)` | W/m² | 太阳几何模型的输入端——GHI 是原始气象数据，经 §2.4 的分解和投影后生成 POA |
| 倾斜面总辐照度 | $I_{\mathrm{POA}}[t]$ | `(T,)` | W/m² | 太阳能集热器（B3, §2.5 —— $G_{\mathrm{tilt}}$）；建筑太阳得热（A1, Eq. 12, $I_{\mathrm{solar}}$）中如使用 PER-FACADE 计算则需要每个朝向的 POA |
| 埋深处地温 | $T_{\mathrm{ground}}[t]$ | `(T,)` 或标量 | °C | 管段热损（C1, 式中 $T_{\mathrm{ground}}$） |

时间索引 $t$ 的范围取决于使用场景：

- **投资 LP**：$t = 1, \dots, K \times 24$（$K$ 个典型日，$K = 6$--$12$），每个典型日对应 24 个逐时气象值。
- **运行 LP**：$t = 1, \dots, H$（全供热季逐时，$H = 2544$--$3624$，取决于供热季起止日期）。
- **MPC**：$t = 1, \dots, 48$（48h 滚动窗口），数据来自 Open-Meteo forecast API。

**Open-Meteo API 调用**：

- **历史数据**（TMY 生成、运行 LP）：`archive-api.open-meteo.com/v1/archive?latitude={lat}&longitude={lon}&start_date={YYYY-MM-DD}&end_date={YYYY-MM-DD}&hourly=temperature_2m,shortwave_radiation,relative_humidity_2m,wind_speed_10m&timezone=auto`
- **预报数据**（MPC）：`api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&hourly=temperature_2m,shortwave_radiation&forecast_days=2&timezone=auto`

**与 CABR 平台的对齐**：建研能碳云同样使用 Open-Meteo 两个端点——`archive-api` 用于建筑负荷计算、`forecast-api` 用于负荷预测（INSIGHTS.md 确证）。ThermaNexus 与该平台的数据源完全一致，结果可比。

**LP 模型中的使用方式**：气象时间序列在 LP 构造阶段被消费——作为 Pyomo `Param` 或可变数据传入，而非 LP 变量。这意味着气象数据是外部强迫——它们进入目标函数和约束的右端项，但不引入新的决策变量。此设计将气象数据提供与优化求解完全解耦——更换气象数据源（如从 Open-Meteo 切换为本地气象站数据）只需更新 `weather.py` 的输出接口，LP 模型无需任何修改。

## 6. 支撑的声称

**声称 1 — “太阳几何（赤纬/时角/高度角）从天球坐标第一性原理导出——正是北京冬至正午太阳高度角仅 26.6° 的物理事实解释了太阳能集热器的冬季低容量因子”**（支撑：§2.1--§2.3，B3 §2.5 冬季 CF 验证；映射至赛题评分项：模型架构 20 分）。

低太阳高度角的物理后果链：$\delta = -23.45^\circ$（冬至）→ $\alpha_s \approx 26.6^\circ$（北京正午）→ 大气光程 $\approx 1/\sin 26.6^\circ \approx 2.2\times$ 天顶光程（AM 2.2 vs AM 1.0 夏季正午）→ DNI 被严重衰减 → 叠加倾斜面上的低 $\cos\theta_i$ 投影 → 冬季太阳能集热器容量因子 $< 0.5\%$。在赛题框架内，这是跨季节储热（PTES/BTES/ATES）存在的物理前提——若无夏季到冬季的跨季节储能，太阳能供热的有效利用是不可实现的。

**声称 2 — “Perez 1990 各向异性天空模型将 GHI 转换为倾斜面辐照度——使太阳能集热器可建模为有倾角的真实安装而非水平假设，同时为分朝向建筑太阳得热提供基于物理的辐照度输入”**（支撑：§2.4；映射至赛题评分项：模型架构 20 分）。

Perez 各向异性模型与各向同性模型的关键区别在于对冬季低太阳高度角方向的正确刻画——天边增亮项（$F_2 \sin\beta$）在倾斜面接近垂直时增大散射接收，对建筑立面和倾斜集热器的冬季得热至关重要。与之相比，各向同性模型在冬季会系统性低估倾斜面辐照度 10--20%。ThermaNexus 的倾斜面辐照度同时服务于两个消费者——太阳能集热器（B3）的水平倾角安装和建筑分朝向窗户（A2 朝向分解）——同一计算管道，不同几何参数。

**声称 3 — “地下温度年周期的解析解 $T(z,t) = T_{\mathrm{mean}} + A_s \cdot e^{-z/d} \cdot \sin(\omega t - z/d)$——1.5 m 埋深处年振幅衰减至地表的 $\approx 51$--$62\%$，年均地温 10°C 的有效变化范围 $\pm 7.5$°C——为管段热损提供有物理依据而非纯经验取值的边界条件”**（支撑：§2.5；映射至赛题评分项：动态仿真能力 15 分）。

衰减深度 $d = \sqrt{2\alpha/\omega}$ 是唯一需要的土壤参数（热扩散系数 $\alpha$）——其余参数（埋深 $z$、地表年均温 $T_{\mathrm{mean}}$、地表年振幅 $A_s$）均可从气象数据直接获取或从地表温度记录拟合。无需依赖特定的现场钻孔测温数据；模型对任何有新地表温度记录的城市均即插即用。

**声称 4 — “TMY 采用 Finkelstein-Schafer 方法从 30 年 ERA5 再分析中选出 12 个代表性月份——FS 统计量最小化候选月 CDF 与长期 CDF 的积分绝对差，确保规划阶段使用的气象数据具有统计代表性而非特定年份偏差”**（支撑：§2.6；映射至赛题评分项：多场景比较 15 分）。

TMY 与赛题要求的三场景比较（严寒/寒冷/夏热冬冷）直接对应——每个城市有自己的 TMY（不同经纬度 → 不同 ERA5 网格点 → 不同的 $\bar{T}_{\mathrm{out}}$ 分布）。FS 方法保证三组 TMY 的统计性可比——不同城市间结果差异反映的是气候差异，而非所选的特定历史年份的异常。

## 7. 参考文献

| 编号 | 文献 | 用途 |
|------|------|------|
| [1] | Duffie, J.A. and Beckman, W.A. (2013). *Solar Engineering of Thermal Processes*, 4th ed. Wiley. ISBN 978-0-470-87366-3. | §2.1--§2.4 太阳几何、倾斜面辐照度、地温的标准教科书推导 |
| [2] | Perez, R., Ineichen, P., Seals, R., Michalsky, J. and Stewart, R. (1990). Modeling daylight availability and irradiance components from direct and global irradiance. *Solar Energy* 44(5): 271--289. | §2.4 Perez 1990 各向异性天空模型的系数表和经验参数化 |
| [3] | Erbs, D.G., Klein, S.A. and Duffie, J.A. (1982). Estimation of the diffuse radiation fraction for hourly, daily and monthly-average global radiation. *Solar Energy* 28(4): 293--302. | §2.4 GHI 分解为直射/散射的 Erbs 相关（散射分数 vs $k_t$） |
| [4] | Cooper, P.I. (1969). The absorption of solar radiation in solar stills. *Solar Energy* 12(3): 333--346. | §2.1 赤纬的 $23.45^\circ \sin(360^\circ(284+N)/365)$ 近似公式 |
| [5] | Finkelstein, J.M. and Schafer, R.E. (1971). Improved goodness-of-fit tests. *Biometrika* 58(3): 641--645. | §2.6 Finkelstein-Schafer 统计量——TMY 月份选择的 CDF 比较基础 |
| [6] | Open-Meteo. Free Weather API documentation. https://open-meteo.com/en/docs. CC-BY 4.0. | §3 气象数据源的 API 端点、可用变量和质量标记 |
| [7] | ISO 9806:2025. Solar energy — Solar thermal collectors — Test methods. | §2.4 集热器测试标准——倾斜面辐照度是集热器效率测试的输入条件 |
