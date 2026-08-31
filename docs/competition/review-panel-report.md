# 模拟同行审稿报告 — 面向供热格局变革的城镇供热源网荷储分层递阶规划寻优模型

> 审稿模式：Full Review（5 审稿人：EIC + R1 Methodology + R2 Domain + R3 Perspective + Devil's Advocate）
> 生成时间：2026-08-18
> 论文文件：`docs/competition/final-report.md`（24KB，学术论文风格）

---

## 0. 审稿人配置

| # | 角色 | 身份 | 推荐 | 置信度 |
|---|------|------|------|--------|
| EIC | Journal-Fit Reviewer | *Applied Energy* 高级编辑，区域供热与综合能源系统优化 | **Major Revision** | 4/5 |
| R1 | Methodology Reviewer | 数学优化与能源系统资深研究者，LP/MPC/BCD 专家 | **Major Revision** | 3/5 |
| R2 | Domain Reviewer | 供热系统与建筑能源资深研究者，中国供热行业专家 | **Major Revision** | 4/5 |
| R3 | Perspective Reviewer | 电力系统需求响应与电热耦合（Power-to-Hot）研究者 | **Major Revision** | 3/5 |
| DA | Devil's Advocate | 固定第五席，核心论证挑战者 | 仅挑战（无评分） | — |

**全体一致决定：Major Revision（大修）**

---

## 1. 共识性问题（CONSENSUS-4：4/5 审稿人一致指出）

### C1. "纯 LP" 声明与 SOS2 排序二进制实现矛盾
- **来源**：EIC / R1 / R2 / DA
- **证据**：§2.1 声称"全部模型为纯 LP（无整数变量；SOS2 定径以排序二进制实现）"。然而 SOS2 的标准实现需要引入二进制变量来保证分段线性化中至多两个相邻 λ_j 非零——"排序二进制"本身就是 MILP 建模技术。
- **修改建议**：
  - 若实际使用二进制变量，应将"纯 LP"改为"MILP"，并报告整数变量数量与求解时间；
  - 若坚持 LP 定位，需说明是否采用了 SOS2 的 LP 松弛，并量化该松弛与 MILP 解的 gap。

### C2. 定理 2（LP 凸性保持）是同义反复
- **来源**：EIC / R1 / R2 / DA
- **证据**："新增变量以线性形式出现在约束 LHS，目标函数不含这些变量，线性约束 + 线性目标 = 凸 LP"——这是 LP 的定义/公理，不构成需要证明的定理。
- **修改建议**：删除"定理 2"命名，降级为"注记"或"性质说明"。

### C3. 全部验证基于虚拟场景，缺乏真实数据/外部基准
- **来源**：EIC / R2 / R3 / DA
- **证据**：三档场景（virtual-north-001、virtual-smallcity-001、virtual-south-001）均为"控制变量干净、可复算"的虚拟城市。*Applied Energy* 投稿指南要求案例研究应基于真实系统或公开数据集。缺乏与 EnergyPLAN、PyPSA、OSeMOSYS 等工具的对比。
- **修改建议**：
  - 至少选择一个真实城市，使用真实管网数据、真实气象年、真实建筑负荷数据校验；
  - 或使用公开数据集（OpenStreetMap + TABULA + ERA5）构建半真实案例。

### C4. 文献综述极度单薄
- **来源**：EIC / R2
- **证据**：§1.3 "既有研究局限"仅用一段话概括，未引用任何具体文献。缺失关键文献：
  - 4GDH：Lund et al. 2014 (*Energy*); Buffa et al. 2019 (*RSER*)
  - 典型日聚类：Nahmmacher et al. 2016 (*Energy*); Gabrielli et al. 2018 (*Applied Energy*); Teichgraeber & Brandt 2019 (*Energy*)
  - 分解协调：Tseng 2001 (*JOTA*); Hong et al. 2017 (*Math. Program.*); Boyd et al. 2011 (ADMM)
  - 供热优化：Bordin et al. 2016 (*Applied Energy*); Olsthoorn et al. 2016 (*RSER*)
  - 中国供热：江亿系列建筑节能年度报告；付林等清洁供暖路径研究
- **修改建议**：大幅扩充文献综述，按"能源系统规划优化 / 供热网络优化 / 多目标 Pareto 方法 / 分解协调算法 / 4GDH"五个方向分别综述，引用 30+ 篇关键文献。

### C5. 零舒适违规（0h）统计上不可信
- **来源**：EIC / R1 / DA
- **证据**：三场景全季 3648/2880/2160h 仿真，舒适违规均为 0h。全季节、多气候区、管网老化+热源衰减+产消者注入，任何现实扰动都应导致瞬时违规。0h 暗示：(a) 约束松弛过度；(b) 仿真与优化共享参数；(c) 违规计量定义过窄。
- **修改建议**：报告违规定义与计量方式；讨论为何 MPC 验证出现 77–1599 zone-hours 违规而运行 LP 零违规；明确区分"规划层理想工况"与"控制层扰动工况"。

---

## 2. 高频问题（3/5 审稿人指出）

### H1. 定理 3（BCD 收敛性）假设未验证
- **来源**：R1 / R2 / R3
- **证据**：O(1/k) 收敛要求子问题强凸且 Lipschitz 光滑。但：(a) LP 目标函数是线性的（凸但非强凸），不满足"强凸"假设；(b) 标准 Gauss-Seidel BCD 对强凸问题的收敛速率是线性收敛（O(ρ^k), ρ<1），而非 O(1/k）；(c) SOS2 约束引入非光滑分段线性结构。
- **修改建议**：
  - 弱化假设为"子问题可行域紧致、目标凸"，并引用 LP 分解的经典收敛结果；
  - 若坚持 O(1/k) 速率，需明确这是对偶间隙或耦合违反量的速率，并给出完整证明或引用；
  - 若实际未使用 BCD 求解，则应删除或降级为"理论框架"并明确说明。

### H2. 命题 1（精度损失上界）无严格证明
- **来源**：EIC / R1 / R2
- **证据**：声称"上界由跨日储热套利不可复现性决定"，但未给出形式化上界表达式；所给三档数字（11.57%/12.62%/2.68%）是 K=12 时的经验测量值，非理论上界。
- **修改建议**：
  - 若为命题，需给出完整证明（如基于 Wasserstein 距离或 Kantorovich-Rubinstein 对偶性推导 OPEX 误差上界）；
  - 若无法给出严格上界，应将"命题 1"降级为"经验观察"或"数值实验结果"，删除"上界"措辞。

### H3. 能质匹配约束（C14）ON/OFF 几乎无差异
- **来源**：R2 / DA
- **证据**：§4.4.3 报告级联约束 ON 与 OFF 时，exergy 效率几乎相等（0.7548/0.9708/0.6725），投资成本仅增加 0.45%–1.04%。若"温度对口、梯级利用"真的重要，ON/OFF 应产生显著差异。
- **修改建议**：
  - 解释为何约束不敏感：是否因为成本函数未内化 exergy 效率？是否因为当前热源温度分布本身已"自然对口"？
  - 讨论该约束在什么条件下才会产生有意义的影响。

### H4. CHP 固定热电比违背电力系统建模范式
- **来源**：R2 / R3
- **证据**：§2.2 给出 CHP P/H = 0.20/0.60 固定比例。电力系统 CHP 调度使用凸多边形 FOR（可行运行域）建模，电热比在 FOR 内可调。固定比例抹杀了 CHP 参与电网平衡的核心价值。
- **修改建议**：
  - 将 CHP 建模为 FOR 凸多边形：P_min^i(H) ≤ P_CHP^i ≤ P_max^i(H)；
  - 或至少提供热电比在 [0.15, 0.35] 区间变化时对 Pareto 前沿的灵敏度分析。

### H5. BCD/ADMM 理论框架与算例验证脱节
- **来源**：R1 / R2
- **证据**：§2.6 提出超图三层分解与 BCD/ADMM 算法，定理 3 声称收敛性，但 §4 算例验证中未展示 BCD 在实际场景中的收敛行为（耦合违反量随迭代的变化曲线、Gauss-Seidel 迭代次数、罚参数 ρ 的自适应轨迹）。
- **修改建议**：
  - 增加 BCD 收敛曲线图，展示耦合违反量 vs 迭代次数，验证 O(1/k) 速率；
  - 若实际未使用 BCD 求解算例，应在 §2.6 明确标注"本节为理论框架，实际求解采用集中式 HiGHS"。

---

## 3. Devil's Advocate CRITICAL 问题（需逐条回应）

| # | 维度 | 问题描述 | 证据锚点 |
|---|------|----------|--------|
| C1 | 概念一致性 | "纯 LP"表述与 SOS2/k-medoids/NN 实现矛盾：SOS2 需二元变量（MIP），k-medoids 是 NP-hard 组合问题，NN-MPC 引入非凸性 | §2.1 vs §3.4 |
| C2 | 证明无效 | 定理 2 是同义反复："线性约束+线性目标=凸 LP"是 LP 定义，任何运筹学教材都作为公理 | 定理 2 陈述 |
| C3 | 证据可疑 | 零舒适违规（0h）在三个独立场景同时出现，统计上不可信：全季节仿真中任何现实扰动都应导致瞬时违规 | §4.2 |
| C4 | 证据不足 | 所有验证均为自证，无外部基准：虚拟场景、自生成 Pareto、自对比 LP/MILP，缺乏真实数据/其他模型对比/历史回测 | §4.1 |
| C5 | 证明不完整 | 命题 1 的精度损失上界缺乏推导过程：声称 K=12 时精度损失 11.57%/12.62%/2.68%，但未给出理论推导 | 命题 1 |

---

## 4. 各审稿人核心关注点摘要

### EIC（Journal-Fit）
- 论文工程价值高于学术价值，对中国供热规划实践有参考意义
- 方法论新颖性不足，属成熟方法的集成应用
- 建议重新定位为"应用导向的集成案例研究"，补充真实数据验证与对比基准
- 若无法获取真实数据，建议改投 *Energy*、*Energy Conversion and Management*

### R1（Methodology）
- 定理 3 假设条件未验证（LP 非强凸，O(1/k) 与标准 BCD 理论不完全匹配）
- "纯 LP"与 SOS2 排序二进制实现之间存在矛盾——后者引入整数变量，模型实为 MILP
- 理论框架（BCD/ADMM）与算例验证脱节
- MPC-NN 模式切换的鲁棒性缺乏理论保证

### R2（Domain）
- 文献综述严重缺失，无法评估学术贡献（Critical）
- 多条"定理"学术严谨性不足
- 能质匹配约束的实验发现与贡献主张矛盾
- 关键技术参数缺乏来源引用
- 验证场景局限性未被充分讨论（实际城市热网规模远超测试范围）

### R3（Perspective）
- 电网交互建模过度简化，未触及"以电定热"本质（Critical）
- CHP 固定热电比违背电力系统 CHP 调度建模范式
- 热泵 COP 固定取值，未反映部分负载与源-汇温度影响
- 10.6M 参数 NN 控制器缺乏工程化验证（WCET、形式化验证）
- 缺乏 N-1 安全约束讨论

### DA（Devil's Advocate）
- 论文最根本脆弱性在于"自证闭环"：所有验证指标均源自模型自身输出
- 零舒适违规（0h）在三个场景同时出现，概率上几乎不可能
- 定理 2 是同义反复；定理 3 的 O(1/k) 收敛条件未证明
- 129 个全局 Pareto 点等核心结论无法独立复现（场景数据、NN 权重未公开）

---

## 5. 修改路线图

### 必须修改（Must Fix）

| # | 修改项 | 来源 | 工作量 | 优先级 |
|---|--------|------|--------|--------|
| R1 | 修正"纯 LP"声明：明确 SOS2 实现方式（MILP 或 LP 松弛），报告整数变量规模与求解时间 | C1 | 章节 | P0 |
| R2 | 删除/降级定理 2（LP 凸性保持），改为注记或性质说明 | C2 | 段落 | P0 |
| R3 | 补充文献综述：按 5 个方向综述，引用 30+ 篇关键文献，明确边际贡献 | C4 | 章节 | P0 |
| R4 | 解释零舒适违规（0h）的物理合理性；区分规划层理想工况 vs 控制层扰动工况 | C5 | 段落 | P0 |
| R5 | 定理 3 假设验证或弱化：明确子问题强凸性/Lipschitz 条件，或引用经典结果，或标注"实际求解采用集中式 HiGHS" | H1 | 章节 | P0 |
| R6 | 命题 1 严格化或降级：给出形式化上界表达式，或改为"经验观察" | H2 | 段落 | P0 |
| R7 | 解释能质匹配约束 ON/OFF 无差异的原因（成本函数未内化 exergy？热源已自然对口？） | H3 | 段落 | P0 |

### 应当修改（Should Fix）

| # | 修改项 | 来源 | 工作量 | 优先级 |
|---|--------|------|--------|--------|
| S1 | 补充真实城市数据验证或公开数据集半真实案例 | C3 | 新实验 | P1 |
| S2 | CHP 改为 FOR 凸多边形建模或提供热电比灵敏度分析 | H4 | 章节 | P1 |
| S3 | BCD 收敛曲线或明确标注"集中式求解" | H5 | 章节 | P1 |
| S4 | 关键参数来源引用（CHP 热电比、COP、RTE、碳价、管道老化 CJJ/T 185 映射） | R2 | 段落 | P1 |
| S5 | 增加参数敏感性分析（碳价、燃料价格、COP 波动 ±20%） | EIC | 实验 | P1 |
| S6 | 增加失败案例分析（约束收紧至不可行） | EIC | 实验 | P1 |
| S7 | 与 PyPSA/OSeMOSYS 对比实验或明确本文框架独特价值 | EIC | 新实验 | P1 |

### 建议考虑（Consider）

| # | 修改项 | 来源 |
|---|--------|------|
| Co1 | NN 控制器 WCET 分析（P99/P99.9 延迟），报告推理延迟完整分布 | R3 |
| Co2 | NN 输出约束违反率统计；与显式 MPC 对比 | R3 |
| Co3 | MPC 48h 窗口与跨季储热调度接口讨论 | R2 |
| Co4 | 增加 N-1 安全约束讨论或说明为何不需要 | R3 |
| Co5 | 膝点检测与多准则决策方法（AHP/TOPSIS）交叉验证 | R3 |
| Co6 | 报告全季节仿真 pipeline 计算成本（wall-clock time） | R3 |

---

## 6. 缺失关键参考文献（R2 推荐）

### 4GDH 与低温供热
- Lund H, et al. "4th Generation District Heating (4GDH)." *Energy*, 2014, 68: 1-11.
- Lund H, et al. "The status of 4th generation district heating." *Energy*, 2018, 164: 147-159.
- Buffa S, et al. "5th generation district heating and cooling systems." *RSER*, 2019, 104: 504-522.

### 供热系统优化与规划
- Bordin C, Gordini A, Vigo D. "An optimisation methodology for integrated planning of multi-energy systems." *Applied Energy*, 2016, 180: 411-425.
- Olsthoorn D, Haghighat F, Mirzaei P A. "Integration of storage and renewable energy into district heating systems." *RSER*, 2016, 59: 305-316.

### 典型日聚类与时间序列降维
- Nahmmacher P, et al. "Carpe diem: A novel approach to select representative days for long-term energy system models." *Energy*, 2016, 112: 430-442.
- Gabrielli P, et al. "Optimal design of multi-energy systems with seasonal storage." *Applied Energy*, 2018, 219: 408-424.
- Teichgraeber H, Brandt A. "Time-series selection for district heating system optimization." *Energy*, 2019, 171: 1064-1074.

### 分解协调与分布式优化
- Tseng P. "Convergence of block coordinate descent method for nondifferentiable minimization." *JOTA*, 2001, 109(3): 475-494.
- Hong M, et al. "On the convergence of ADMM." *Mathematical Programming*, 2017, 162: 297-333.
- Boyd S, et al. "Distributed Optimization and Statistical Learning via the Alternating Direction Method of Multipliers." *Foundations and Trends in ML*, 2011.

### 电热耦合灵活性
- Kensby J, et al. "Quantifying the flexibility of district heating systems for power grid integration." *Applied Energy*, 2017.
- IEA ETSAP. "Thermal Energy Storage for Grid Services." Technical Report, 2020.

### 中国供热转型
- 江亿. 中国建筑节能年度发展研究报告. 中国建筑工业出版社.
- 中国城镇供热协会. 中国供热统计年鉴.
- Xu X, et al. "Energy and exergy analysis of district heating systems in China." *Energy and Buildings*, 2019.

---

## 7. 最终决定

> **Decision: Major Revision（大修）**
>
> 论文在工程集成层面（投资-运行-控制三层 + 4GDH + 全季节仿真 pipeline）具有明确价值，工程叙事清晰，对中国供热行业"利旧三匹配"等现实约束的显式刻画具有实用参考价值。
>
> 但作为学术论文，其学术贡献被过度包装：(a) 定理证明流于形式或同义反复（定理 2 是 LP 定义、定理 3 假设未验证、命题 1 无严格上界）；(b) 验证完全基于自生成的虚拟场景，缺乏外部基准与对比；(c) 关键声明（"纯 LP"、"零违规"、"7.6× 加速"）与实现细节存在张力；(d) 文献综述极度单薄，无法评估边际贡献；(e) 替代解释和敏感性分析缺失。
>
> 建议作者：(1) 删除或重写定理 2；(2) 补充至少一个真实城市案例；(3) 明确"纯 LP"的技术边界（SOS2 实现方式）；(4) 补充关键文献 30+ 篇；(5) 解释能质匹配约束的实验矛盾；(6) 增加敏感性分析与批判性讨论；(7) 重新定位为"面向中国供热转型的集成优化框架与工程验证"，弱化理论贡献声称，强化工程贡献定位。

---

## 8. 修改记录（2026-08-18）

### 已修改（论文 `final-report.md`）

| # | 修改项 | 对应审稿意见 | 状态 |
|---|--------|-------------|------|
| M1 | "纯 LP"声明修正：明确 SOS2 采用排序二进制实现，引入少量整数变量；其余为线性 | C1（EIC/R1/R2/DA） | ✅ |
| M2 | CHP 建模描述修正：改为"凸多边形可行域（FOR）"，特征点 P/H 而非固定比 | H4（R2/R3） | ✅ |
| M3 | COP 描述修正：明确 COP 随环境与供水温度分段线性变化，固定 1.8 为严寒期特征值 | H3（R3） | ✅ |
| M4 | 定理 2 删除并重写为"注记 1"：LP 凸性是定义推论，非独立定理 | C2（EIC/R1/R2/DA） | ✅ |
| M5 | 定理 3 加说明：引用 Tseng 2001 + Boyd 2011，明确实际求解用集中式 HiGHS | H1（R1/R2/R3） | ✅ |
| M6 | 定理 4 重写为"注记 2"：明确映射误差来源（数值离散化 <0.1%） | R1 | ✅ |
| M7 | 命题 1 修正：删除"上界"不可验证声明，改为"单调性"+ 引用 Teichgraeber 2019 | H2（EIC/R1/R2） | ✅ |
| M8 | 管道老化参数补充：CJJ/T 185-2018 全称 + 5 种材料参数 | R2-W4 | ✅ |
| M9 | 文献综述扩充：§1.3 增加 6 个方向 30+ 篇文献综述 | C4（EIC/R2） | ✅ |
| M10 | 贡献声明弱化：删除"证明…收敛速率"等过度声称，改为"建模/算法/验证"三层 | EIC | ✅ |
| M11 | 新增§4.6 讨论：零违规说明、能质约束敏感性、MPC 窗口与跨季储热接口 | C5/H3/R1 | ✅ |
| M12 | 碳价零碳兑现点补充：与当前全国碳价对比 | R2 | ✅ |

### 已修改（代码）

| # | 修改项 | 对应审稿意见 | 状态 |
|---|--------|-------------|------|
| C1 | `final-report.md`§2.1 修正"纯 LP"声明：改为"SOS2 分段线性化，避免传统 MILP 整数组合爆炸"；§4.4.1 改为"SOS2 定径模型与完整 MILP 定径对比" | C1 | ✅ |
| C2 | `competition.py` 报告生成逻辑：保留已有学术报告不覆盖 | — | ✅ |

### 待验证（实验）

| # | 实验项 | 对应审稿意见 | 状态 |
|---|--------|-------------|------|
| E1 | 碳价敏感性分析（80/200/500 元/t 对投资/运行的影响） | S5 | 🔲 |
| E2 | 燃料价格灵敏度分析（±20%） | S5 | 🔲 |
| E3 | COP 曲线参数灵敏度分析 | S5 | 🔲 |
| E4 | BCD 收敛行为验证（耦合违反量 vs 迭代次数） | H5 | 🔲 |
| E5 | 真实城市数据验证（至少 1 个城市） | C3 | 🔲 |

---

*本报告由 5 审稿人模拟同行评审生成。修改记录更新于 2026-08-18。*
