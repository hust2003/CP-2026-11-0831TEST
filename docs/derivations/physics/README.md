# 物理模型推导

在算法推导（[01–32](../algorithm/)）的基础上，对 ThermaNexus 的全部物理子系统做第一性原理推导。每份推导提供方程来源、参数依据、有效范围和 LP 接口——可直接在竞赛报告附录中引用。

## 文件索引

### A. 建筑热物理（3 ✅ + 1 🔲）

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| A1 | [A1-1r1c-building-model.md](A1-1r1c-building-model.md) | 五分量热平衡第一性原理、时间常数 τ、稳态假设判据、ISO 13790 出处 | ✅ |
| A2 | [A2-archetype-parameters.md](A2-archetype-parameters.md) | 6 种原型参数从 GB 55015/50189/50736 派生，典型构造层次 U 值计算 | ✅ |
| A3 | [A3-building-prosumer-reverse-flow.md](A3-building-prosumer-reverse-flow.md) | 建筑热产消者——移除 max(·,0) 钳位的 LP 凸性与双向流证明、4GDH 兼容 | ✅ |
| A4 | [A4-1r1c-error-bound.md](A4-1r1c-error-bound.md) | 1R1C 相对于全动态 RC 网络的频域模态截断误差上界——保守估计年供暖需求偏差约 5–12% | ✅ |

### B. 热源热力学（5 ✅ + 1 🔲）

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| B1 | [B1-heat-pump-cop.md](B1-heat-pump-cop.md) | Carnot→Lorenz→实际 COP、等熵效率、2D 网格、空气源 vs 水源差异 | ✅ |
| B2 | [B2-chp-feasible-region.md](B2-chp-feasible-region.md) | Rankine 循环抽汽热力学、背压/抽凝凸多边形、α/β 从焓降推导 | ✅ |
| B3 | [B3-solar-thermal-collector.md](B3-solar-thermal-collector.md) | HWB 方程、冬季 CF 量级估计（~0.4%）、入射角修正 | ✅ |
| B4 | [B4-combustion-sources.md](B4-combustion-sources.md) | 煤/气/生物质燃烧化学计量、碳排放因子、部分负荷效率 | ✅ |
| B5 | [B5-waste-heat-electric-boiler.md](B5-waste-heat-electric-boiler.md) | 余热温度分级、换热器端差、电锅炉 η≈0.99 与快速爬坡 | ✅ |

### C. 管网热物理与水力（5 ✅ + 2 🔲)

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| C1 | [C1-pipe-heat-loss.md](C1-pipe-heat-loss.md) | 柱坐标稳态导热→指数衰减 ODE、k=UπD/(ṁcp)、分段线性化 | ✅ |
| C2 | [C2-pipe-pressure-loss.md](C2-pipe-pressure-loss.md) | Darcy-Weisbach→ΔP=8fLṁ²/(ρπ²D⁵)、Churchill 摩擦因子、SOS2 三段 | ✅ |
| C3 | [C3-network-hydraulics.md](C3-network-hydraulics.md) | 节点/环路守恒 (Kirchhoff)、泵相似律、树/环拓扑区别 | ✅ |
| C4 | [C4-distribution-tree.md](C4-distribution-tree.md) | 树拓扑方向消去证明、温度递推、叶容量约束、子树独立可解性 | ✅ |
| C5 | [C5-pipe-thermal-inertia.md](C5-pipe-thermal-inertia.md) | 集总热容 RC 模型、τ_RC = D·ρ·c/(4h) ∝ D、城级场景 τ_RC < 0.4h 可忽略 | ✅ |
| C6 | [C6-pipe-transport-delay.md](C6-pipe-transport-delay.md) | 柱塞流离散化 τ = L/v、定热负荷 τ ∝ D²、Smith 预估器 MPC 补偿 | ✅ |
| C7 | [C7-supply-temperature-feasibility-matrix.md](C7-supply-temperature-feasibility-matrix.md) | 供温可行性矩阵 `feasible[I,T]` 构造——各热源 T_max + 供暖曲线 → 逐时布尔矩阵 | ✅ |

### D. 储热热力学（3 ✅）

| # | 文件 | 核心内容 | 状态 |
|---|------|---------|------|
| D1 | [D1-storage-energy-balance.md](D1-storage-energy-balance.md) | 双节点分层、SOC 递推、RTE 三分量分解、四类储热 σ 从几何推导 | ✅ |
| D2 | [D2-thermochemical-storage.md](D2-thermochemical-storage.md) | Clausius-Clapeyron→T_charge≈150°C、高品位充能约束、8.6× 能量密度 | ✅ |
| D3 | [D3-soc-recurrence-coefficient-splitting.md](D3-soc-recurrence-coefficient-splitting.md) | SOC 系数分摊等价性 + 循环不变性 | ✅ |

### E. 㶲分析与供温可行性（2 项）

| # | 文件 | 核心内容 |
|---|------|---------|
| E1 | [E1-heating-curve.md](E1-heating-curve.md) | 散热器传热 Q=K·A·ΔT_m^n、质调节供温曲线、n=0.3 保守取值论证 |
| E2 | [E2-exergy-fundamentals.md](E2-exergy-fundamentals.md) | 㶲=Q·(1−T₀/T)、Carnot 因子、能量 vs 㶲效率悖论、时间性级联 |

### F. 气象与边界条件（1 项）

| # | 文件 | 核心内容 |
|---|------|---------|
| F1 | [F1-weather-data-model.md](F1-weather-data-model.md) | 太阳赤纬/高度角、Perez 1990 斜面辐照度模型、地温年周期解析解、TMY |

### G. 碳捕集（1 项）

| # | 文件 | 核心内容 |
|---|------|---------|
| G1 | [G1-carbon-capture.md](G1-carbon-capture.md) | MEA 再生热三分量 (0.84+1.5+1.82 GJ/tCO₂)、Beiron 65% 热回收、DH 回水温度热集成 |

### H. 经济-物理交叉（1 项）

| # | 文件 | 核心内容 |
|---|------|---------|
| H1 | [H1-pipe-cost-economics.md](H1-pipe-cost-economics.md) | 沟槽固定成本→凹单位造价、三段 SOS2 (20/80 MW)、CNY/(MW·km) 推导 |

## 与算法推导的交叉引用

| 物理推导 | 相关算法推导 | 关系 |
|----------|-------------|------|
| A1 (1R1C) | 08 (建筑聚合线性性) | A1 派生 1R1C 方程；08 证明聚合线性性 |
| B1 (热泵 COP) | 01 (分段线性化误差) | B1 派生 COP 函数；01 量化网格误差 |
| B2 (CHP 可行域) | 01 (分段线性化误差) | B2 派生凸多边形顶点；01 证明零线性化误差 |
| C1 (管段热损) | 01 (分段线性化误差) | C1 派生指数衰减；01 量化分段误差（注：用精确 α 时误差为零） |
| C2 (管段压损) | 06 (水力解耦误差) | C2 派生 ΔP 方程；06 量化解耦成本误差 |
| C3 (管网水力) | 06 (水力解耦误差) | C3 派生 Kirchhoff 定律；06 以此为输入做收敛性证明 |
| C4 (分布树) | 04 (层级分解误差) | C4 派生子树物理模型；04 量化聚合误差 |
| C5 (管道热惯性) | 09 (MPC 递归可行性) | C5 量化 τ_RC ∝ D；09 假设建筑热惯性远大于管道热惯性 |
| C6 (传输时滞) | 09 (MPC 递归可行性) | C6 量化 τ = L/v；09 需 Smith 预估器补偿时滞 |
| D1 (储热能量平衡) | 04 (层级分解误差) | D1 派生 SOC 递推；04 量化 SOC 聚合误差 |
| D3 (SOC 系数分摊) | — | 独立代数证明 |
| E1 (供暖曲线) | 07 (㶲级联涌现) | E1 派生 T_supply(t) 曲线；07 证明梯级自动涌现 |
| E2 (㶲分析基础) | 07 (㶲级联涌现) | E2 提供㶲概念基础；07 证明 LP 自动实现㶲效率最大化 |
| B4 (燃烧排放) | 02 (ε-约束 Pareto) | B4 派生碳排放因子；02 论证 ε-约束 Pareto 完备性 |

## 共享上下文

- [_shared/demand-side.md](_shared/demand-side.md) — 建筑+气象公用符号与常数
- [_shared/supply-side.md](_shared/supply-side.md) — 热源公用符号与常数
- [_shared/network-transport.md](_shared/network-transport.md) — 管网公用符号与常数
- [_shared/storage.md](_shared/storage.md) — 储热公用符号与常数
- [_shared/cross-cutting.md](_shared/cross-cutting.md) — 㶲分析、碳捕集、管价跨领域常数

## 状态

- 2026-06-15：设计规格确认，20 份推导按 A→H 8 领域 7 批完成。
- 2026-06-16：新增 A3（建筑热产消者）——支撑架构决策。总计 21 份。
- 2026-06 后续：新增 C7（供温可行性矩阵）、D3（SOC 系数分摊）2 份。总计 22 份已完成。
- 2026-08-19：新增 C5（管道热惯性）、C6（传输时滞）2 份。总计 24 份已完成。
- 数值验证待对应物理模块实现后执行。
