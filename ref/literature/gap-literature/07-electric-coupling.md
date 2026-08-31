# #7/#18 "以电定热" + 储热套利

从"以热定电"转向"以电定热"，储热+电锅炉参与调峰。电网变量已创建但套利逻辑待验证。

## 核心文献

### 已有分析文献（analysis/）

| 文献 | 来源 | 关键点 | 全文 |
|------|------|--------|------|
| Wang X. et al. (2021) | 01-filter 🟢#2 ❌ | 电-热联合规划——水力约束分段线性化+凸二次松弛 | ❌ |
| Li Y. et al. (2020) — 299引 | 04-cross-disciplinary Field 2 #6 ✅ | 建筑热惯性作为灵活性资源 | ✅ |
| Xue Y. et al. (2020) — 89引 | 04-cross-disciplinary #3 ❌ | 电-热异构分解调度——EPS 发 LMP，DHS 返边界功率 | ❌ |
| Troitzsch S. et al. (2020) — 6引 | 04-cross-disciplinary #4 ❌ | 热-电联合 DLMP——NodeResponse.marginal_price 概念来源 | ❌ |
| Fischer & Madani (2017) — 377引 | 01-filter 🟡#3 ❌ | 智能电网中 HP 灵活性综述——MPC 为主导范式 | ❌ |
| Wang Q. et al. (2017) — 250引 | 04-cross-disciplinary #1 ❌ | Flexible Ramping Products 综述 | ❌ |
| Wu C. et al. (2016) — 93引 | 04-cross-disciplinary #2 ❌ | 风险限制经济调度+FRP | ❌ |

### 电-热耦合（Scopus 新增）

| 文献 | 来源 | 关键点 |
|------|------|--------|
| Golmohamadi H. (2022) — *RSER* 70引 | Scopus 本次 | **DH 系统灵活性并入电力市场综述——最全面** |
| Javanshir N. (2023) — *Energy* 51引 | Scopus 本次 | P2H 在电力+平衡市场中的 DH 网络运行 |
| Sihvonen V. (2024) — *Energy* 48引 | Scopus 本次 | P2H+TES 在 DH 脱碳中的作用 |
| Golmohamadi H. (2021) — *Energy and Buildings* 58引 | Scopus 本次 | 住宅 P2H 灵活性优化响应日前电价 |
| Mollenhauer E. (2018) — *JERT ASME* 81引 | Scopus 本次 | 热泵+TES 增加 CHP 灵活性 |
| **Ceruti A. (2025)** — *ECM* 10引 | Scopus 新 | **可再生能源+储热 DH 设计优化** |
| Powell K.M. (2016) — *Energy* 90引 | Scopus 本次 | TES 实时电力市场成本最小化——多联供 |
| Ghilardi L. (2021) — *Applied Energy* 85引 | Scopus 新 | 多能源系统+DH 管网+热舒适协同优化 |
| Østergaard P.A. (2019) — *Renewable Energy* 73引 | Scopus 本次 | HP+储热在小型 DH 中的商业可行性 |
| Renaldi R. (2017) — *Applied Energy* 178引 | Scopus 新 | 住宅 HP 系统 TES 集成优化 |
| Rolfsman B. (2004) — *Applied Energy* 120引 | Scopus 新 | 电力市场 CHP+DH 优化——经典 |
| Dorotić H. (2020) — *RSER* 45引 | Scopus 本次 | 风电渗透对 P2H 最优容量的影响 |
| Terreros O. (2020) — *Energy* 47引 | Scopus 本次 | 奥地利农村 DH 热泵的电力市场选项 |
| Capuder T. (2014) — *Energy* 134引 | Scopus 本次 | 灵活分布式多联供技术与环境建模 |
| Münster M. (2012) — *Energy* 206引 | Scopus 本次 | 丹麦未来能源系统中 DH 的角色（经典） |

### 储热参与电力市场

| 文献 | 来源 | 关键点 |
|------|------|--------|
| Quaggiotto D. (2021) — *Optimization and Engineering* 38引 | Scopus 已有 | MPC 管理 DH 网络——有无储热对比 |
| Henning D. (1998) — *Int. J. Energy Research* 60引 | Scopus 已有 | CHP+储热+负荷管理成本最小化 |
| Kouhia M. (2019) — *Energy* 40引 | Scopus 已有 | DH 网络作为短期储能 |
| Bachmaier A. (2016) — *J. Energy Storage* 26引 | Scopus 本次 | 城市 TES 空间分布用于电网平衡 |
| Kröger D. (2023) — *Applied Energy* 24引 | Scopus 本次 | 高渗透率柔性供热+EV 的电力市场建模 |

### 中文工程文献（超星）

| 文献 | 关键点 |
|------|--------|
| 展浩等 (2025) 储能科学与技术 | 分时电价下供热管网储能优化——哈工大，多热源并联 |
| 罗艳红等 (2018) 电力系统自动化 | 电-气-热能量枢纽 MILP 配置优化 |
| 潘轩等 (2021) 电力系统及其自动化学报 | 虚拟电厂双阶段调度——利用供用热特性 |

### 已核验文献

| 引用 | 方法核心 |
|------|---------|
| **Golmohamadi, Larsen, Jensen & Hasrat (2022)** — *Integration of flexibility potentials of district heating systems into electricity markets: A review*, Renewable and Sustainable Energy Reviews, 159, 112200. DOI: [10.1016/j.rser.2022.112200](https://doi.org/10.1016/j.rser.2022.112200) | **综述**：DH灵活性→电力市场。分类：热资源/热单元/储热。控制策略：常规vs先进。交易平台：能量市场→辅助服务 |
| **Ghilardi, Castelli, Moretti, Morini & Martelli (2021)** — *Co-optimization of multi-energy system operation, district heating/cooling network and thermal comfort management for buildings*, Applied Energy, 302, 117480. DOI: [10.1016/j.apenergy.2021.117480](https://doi.org/10.1016/j.apenergy.2021.117480) | **MILP协同优化**：多能源系统+DH管网+热舒适。室内±2℃+供温优化→运行成本↓80% |

### Ghilardi (2021) 方法详解 ✅全文已下载

**方法**：**MILP 协同优化（最接近 ThermaNexus 的框架）**
- 建筑动态热平衡纳入 MILP 调度问题
- 利用建筑蓄热能力增加机组运行灵活性
- 可再生能源+CHP+热泵
- 扩展到 DH 管网模型（12 栋建筑，Parma 大学）

**核心结果**：
- 室内温度±2℃ + 优化供水温度 → 运行成本 ↓80%
- 建筑负荷转移能力在可再生富余或低电价时段发挥主要作用
- DH 管网可作为附加短期储热（改变供温曲线）

**对 ThermaNexus 的启示**：这是发现的最接近 ThermaNexus 框架的文献：
- MILP → 但 ThermaNexus 用纯 LP (SOS2)
- 建筑热惯性 → ThermaNexus 1R1C 已实现
- DH 管网储热 → 当前仅热损模型，无供温优化
- **关键差异**：Ghilardi 的供温优化嵌入 MILP，ThermaNexus 可以类似地增加 T_supply 作为决策变量

### 电力市场柔性概念

上表中的 Wang Q. 2017 和 Wu C. 2016 已合并至"已有分析文献"部分。

## 设计参考

### 当前代码能力

- ✅ `x_grid_import[t]` / `x_grid_export[t]` 变量
- ✅ `electricity_price[t]` 分时电价 Param
- ✅ `electric_balance.py` 平衡约束
- ✅ `build_cost_objective` 含电力成本和电网碳税

### 需验证/补充

1. 储热+电锅炉联合调度能否响应分时电价套利
2. 缺乏电力净负荷曲线（net load）——无"可再生富余→负电价"场景
3. `x_grid_import[t]` 是全局总量，不区分 zone 级电力消费
4. 无电网辅助服务收益（调频、备用容量）
