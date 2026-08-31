# 管网输运共用符号与常数

> 适用文档：C1 (管段热损)、C2 (管段压损)、C3 (管网水力)、C4 (二次管网树)，以及所有涉及管网热损、水力计算的推导。

## 符号表

| 符号 | 含义 | 单位 |
|------|------|------|
| $\dot{m}$ | 质量流量 | kg/s |
| $D$ | 管径（内径） | m |
| $L$ | 管段长度 | m |
| $U$ | 管道总传热系数 | W/(m²·K) |
| $k$ | 单位长度热损系数 $k = U \pi D / (\dot{m} c_p)$ | 1/m |
| $\Delta P$ | 压降 | Pa 或 m H₂O |
| $f$ | Darcy 摩擦系数 | — |
| $\varepsilon$ | 管壁绝对粗糙度 | mm |
| $\mathrm{Re}$ | 雷诺数 $\mathrm{Re} = \rho v D / \mu$ | — |
| $v$ | 流速 | m/s |

## 常数表

| 常数 | 值 | 来源 |
|------|-----|------|
| $\varepsilon_{\mathrm{steel}}$ | 0.045 mm | CJJ/T 34-2022 附录 |
| $\varepsilon_{\mathrm{cast\_iron}}$ | 0.26 mm | CJJ/T 34-2022 附录 |
| $T_{\mathrm{supply,design}}$ | 110°C（一次网设计供水温度） | CJJ 28-2014 |
| $T_{\mathrm{return,design}}$ | 50°C（一次网设计回水温度） | CJJ 28-2014 |
| $T_{\mathrm{ground}}$ | 10°C（管道埋深 ~1.5m 年均地温） | GB 50736-2012 |
| $c_{p,\mathrm{water}}$ | 4.18 kJ/(kg·K) | 工程通用值 |
| $\rho_{\mathrm{water}}$ (100°C) | 958 kg/m³ | 饱和水物性表 |

## 分段管段热损模型

来源：`piecewise.py` SegmentedPipe (lines 185–238)

真实热损沿管道指数衰减：$T_{\mathrm{out}} = T_{\mathrm{ground}} + (T_{\mathrm{in}} - T_{\mathrm{ground}}) \cdot e^{-kL}$

LP 求解时拆为 $n_{\mathrm{seg}}$ 段串联（默认 $n_{\mathrm{seg}} = 3$），每段线性热损：
$$T_{j+1} = T_j - \alpha \cdot (T_j - T_{\mathrm{ground}})$$
其中 $\alpha = 1 - e^{-k L_{\mathrm{seg}}}$。当 $k L_{\mathrm{seg}} \ll 1$ 时退化为 $\alpha \approx k L_{\mathrm{seg}}$。

## 标准/文献索引

| 标准 | 适用范围 |
|------|---------|
| CJJ/T 34-2022 | 城镇供热管网设计标准（管损计算、保温设计、水力计算） |
| CJJ 28-2014 | 城镇供热系统运行维护技术规程 |

## 拓扑术语

- **一次网（primary network）**：热源至热力站的输送主干网，通常呈环状/网状图（meshed graph），约 6 个节点
- **二次网（secondary network）**：热力站至用户末端，呈辐射状树形图（radial tree），3–5 个建筑集群
- **节点（node）**：热源、热力站、管网分支点
- **边（edge）**：管段，带长度、管径、粗糙度、热损系数属性
