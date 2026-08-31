# #3 温度梯级利用 —— "100度能用一次，50度就用不了一次"

与 4GDH 对齐的核心缺口。热需求按温度品位拆分，高品位热源只能服务于高品位需求，余热逐级向下。

## 核心文献

### 已有分析文献（analysis/）

| 文献 | 来源 | 关键点 | 全文 |
|------|------|--------|------|
| Volkova A. et al. (2020) — *Energy* | 已分析 §3 | LTDH 接入 HTDH 回水管的级联方案——回水 40-50℃ 升温至65℃ 供 LTDH | ❌ |
| Kofinger M. et al. (2017) — *Energy Procedia* | 已分析 33引 | 高温用户回水供给低温用户，回温降低 >10K，输送能力↑16% | ❌ |
| Imran M. et al. (2017) — *Energy Procedia* | 已分析 16引 | 热泵将 ~45℃ 回水升温至60℃ 供 LTDH，IRR 14-17% | ❌ |
| Lund et al. (2014) — *Energy* | 01-filter 🟢#22 ✅ | **4GDH 纲领性文献**（2079引）——低温供热、低网损、可再生能源整合 | ✅ EN+CN |
| N'Tsoukpoe et al. (2016) | 01-filter 🟢#5 | TCES 级联储热：高温盐冷凝热充低温盐，㶲效率 1.8x | ❌ |
| Lämmle et al. (2022) | 01-filter 🟡#4 | HP SPF 与供温线性关系：供温每降 1K 则 SPF↑0.10–0.13 | ❌ |
| Li & Svendsen (2012) — 170+引 | 01-filter 🟡#11 | 经典㶲分析——供温从 80/60℃ 降至 55/25℃ 的㶲效率增益 | ❌ |
| Dorotić et al. (2019) — 76引 | 01-filter 🟡#12 | 㶲损作为独立目标的 LP 多目标框架 | ❌ |
| Gong & Werner (2015) — *Renewable Energy* 65引 | 01-filter 🟡#9 | 瑞典/丹麦 DH 供温㶲分析——近三分之二㶲输入在分配链中损失 | ❌ |
| Jie P. (2023) — *Alexandria Engineering Journal* | Scopus 新 2引 | CHP 基 DH 系统基于能量级联利用的散热器面积优化 | ❌ |
| Lu S. (2024) — *Journal of Building Engineering* | Scopus 新 12引 | 中深层地热级联供暖系统日前调度优化 | ❌ |
| Li P. (2026) — *Energy* | Scopus 新 | 熔盐+热水罐级联储热与 350MW CHP 集成 | ❌ |

### 中文工程文献（超星）

| 文献 | 关键点 |
|------|--------|
| 邢晋等 (2021) 电力学报 | "温度对口，梯级利用"——吴仲华总能系统理论在 DH 的表达 |
| 李松秒等 (2020) 煤气与热力 | 散热器+地面辐射用户共存时的级联方案——直接支撑 cascade 约束 |
| 夏雨等 (2018) 区域供热 | 串级换热技术实现梯级供热——降低回温同时保证热舒适 |
| 裴俊强 (2024) 区域供热 | 吸收式换热机组+梯级加热流程——太原热力集团实际工程 |
| 赵然等 (2026) 中外能源 | 中深层地热梯级利用——"集中+分布式"混合模式 |
| 王海超等 (2021) 东北电力大学学报 | 烟气余热梯级回收 + 回水温度对系统能效影响 |
| 李岩等 (2017) 中国电机工程学报 | 多热源梯级加热热网水——高品位高温段，低品位低温预热段 |

### 跨学科：热交换网络综合（HEN）

| 文献 | 来源 | 关键点 |
|------|------|--------|
| Papoulias & Grossmann (1983) — 736引 | 04-cross-disciplinary Field 1 #1 | **转运模型（transshipment model）**——多品位热匹配的 LP，约束矩阵完全幺模 |
| Yee & Grossmann (1990) — 1191引 | 04-cross-disciplinary #2 | 阶段式超结构——同时优化公用工程+换热面积+匹配选择 |
| Cerda et al. (1983) — 237引 | 04-cross-disciplinary #3 | 运输 LP 形式化——在潜在夹点处分割温度区间 |

### 已核验文献

| 引用 | 方法核心 |
|------|---------|
| **Volkova et al. (2020)** — *Energy cascade connection of a low-temperature district heating network to the return line of a high-temperature district heating network*, Energy, 198, 117304. DOI: [10.1016/j.energy.2020.117304](https://doi.org/10.1016/j.energy.2020.117304) | **工程方案比较 + 㶲分析**：两种直接连接方案(混水shunt vs 3管shunt)，技术经济评估。LTDH 接入 HTDH 回水管，回水40-50℃升温至65℃ |
| **Lin, Yue, Ma, Wang & Lu (2026)** — *Multi-objective dispatching optimization of district heating systems based on thermal energy quality coefficients*, Energy, 349, 140645. DOI: [10.1016/j.energy.2026.140645](https://doi.org/10.1016/j.energy.2026.140645) | 㶲效率作为独立目标的 MILP 多目标优化 |
| **Tijani, Untrau, Reneaume, Viot & Serra (2026)** — *Dynamic real-time optimisation of district heating networks with online time-series training and machine learning forecasts*, Energy, 348, 140444. DOI: [10.1016/j.energy.2026.140444](https://doi.org/10.1016/j.energy.2026.140444) | DRTO vs 离线规划：ML 预测(FNN/CNN/LSTM/XGBoost) + 在线再训练逐时重优化；预测不确定下成本/热舒适更稳健 |

### Volkova (2020) 方法详解

**核心概念**：能量级联（sequential energy supply）——LTDHN 分支接入 HTDHN 回水管，利用回水40-50℃余热升温至65℃供 LTDH。

**两种连接方案**：
1. **Mixing shunt**：HTDHN 回水 + 少量供水混合 → LTDHN 供温
2. **3-pipe connection shunt**：需额外管道，独立供回水

**主要发现**：
- 级联将 HTDHN 回温降低数度，减少回水管道热损
- CHP 发电效率提升：回温每降低 1°C，电热比提升 ~5 kWel/MWth
- 烟气冷凝器余热回收增加 10-35%
- 㶲效率显著优于传统独立 LTDH

**对 ThermaNexus 的启示**：该论文是工程方案比较，非 LP 优化。但回温降低对 CHP 效率的非线性提升，可作为未来目标函数中的一项考虑。级联的经济可行性已在实际案例中验证（丹麦、维也纳）。

## 设计参考

### Grade 温度映射（与代码库一致）

```
"high"   → 120°C  (CoalCHP, GasBoiler)
"medium" → 75°C   (AirSourceHP, WaterSourceHP, BiomassBoiler)  
"low"    → 55°C   (ElectricBoiler, SolarThermal, IndustrialWasteHeat)
```

### 约束结构建议

```
每 zone z、每时间 t:
  Σ_{i: source_t_max[i] ≥ T_high} x_out[t,i,z] ≥ demand[t,z] × high_frac  
  Σ_{i: source_t_max[i] < T_low}  x_out[t,i,z] ≤ demand[t,z] × low_frac
```

拆分因子 `high_frac`, `low_frac` 默认设为 0.2 (DHW) 和 0.8 (空间供暖)，可场景配置。

### 关键结论

现有三档 grade 是粗离散化。转运模型（Papoulias & Grossmann 1983）可替换为连续温度区间级联，保持 LP 结构不变。Pinch 分析作为预处理（~100 行 `physics/pinch.py`），不用改 LP 约束，减少收敛问题。21 篇文献中没有任何一篇提供天气依赖的动态品位边界的 LP 约束公式——**这可能是我们独有的贡献**。
