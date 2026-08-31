# 实验源码完善：可展示实验产出的脚本管线（场景补齐 + 对比论证脚本 + 出图管线）

> Status: **Design（待实现）** · Date: 2026-08-13 · 上游：实验计划 spec（2026-08-13-experiment-plan-design）、报告叙事策略（线上 wiki「报告论点与叙事策略」）、实验设计①版（线上 wiki，LP/ε-约束/MPC 口径）

## 1. 背景与目标

报告撰写依赖两类实验产出，当前本地源码均不能直接产出：

1. **主结果实验**（直接跑出来展示，报告 §5 血肉）：三场景端到端、极寒日验证图、Pareto + MAC、典型日调度、负荷持续曲线、SOC/舒适度/Sankey/源荷热力图。核心管线（planning + 全季运行 LP）已就绪，但**出图管线不完整**——`scripts/make_deliverable_figures.py` 只有骨架。
2. **对比论证实验**（论证方法选择，报告 §3/§4 方法论）：Benchmark 峰值设计法、LP vs MILP 尺度律、k-medoids vs k-means、NN vs LP MPC、敏感性 sweep、相变阈值。**大部分脚本缺失**或只有雏形。

本地已有脚本（s1 标定、b1–b6 回归、xian/wuhan 全季）定位是**开发验证/验收**，不是可直接出实验图表的 runner——两者不混用。

本批目标：补齐让实验计划可执行的源码——场景、对比脚本、出图管线，全部带验证（TDD + 冒烟）。

## 2. 范围边界（明确不做）

- **不动 `thermanexus/optimization/` 核心模型**——LP/约束工厂/Pareto 已冻结，实验脚本只消费现有 API。
- **不实现 NSGA-II / RL（SAC/PPO/TD3）/ TOPSIS**——报告叙事策略 §3.7/§3.8 已决策不加入（凸性保证、可行性、叙事一致性）；线上实验设计_0721（NSGA-II+RL 版）**作废不实施**。ε-约束 vs NSGA-II 对比（C4）如做，只做"引用已有理论反例（D1）+ 可选轻量复现"，不引入新依赖。
- **不做真实 NWP 客户端**（P2 延后，api/ 层）。
- **不做制冷楼宇物理**——独立 spec（2026-08-12-district-cooling-physics-design），本批不依赖其落地（mpc_cooling_verify 转绿属其验收）。
- **不重跑数字**——A 组重跑（S9 42 组合 / B2 IRR / 54-zone 水力后验）属实验计划 spec 的前置执行项，非本批源码工作。
- **不引入新第三方依赖**——matplotlib/numpy/pandas/HiGHS 已够用；NSGA-II 对比如实施用自写或纯 Python 实现，不加 pymoo。

## 3. 源码项详细设计

### S1. 场景补齐（前置阻塞项，按用途分两路）

**原则（用户决策 2026-08-13）**：对比实验（C 组）用 composer 生成的**虚拟场景**——参数完全可控、规模可调、生成快，保证控制变量；主结果展示（R 组）用**真实城市**——数据可信度是评审叙事的一部分。

**现状**：`data/derived/` 有 xian-54-001（北方大城市主场景 ✅）、wuhan-001、chengdu-001（**口径 retrofit，非 greenfield**）、virtual-small-001（**4 zones**，非单 zone）。**小城市/南方真实场景 JSON 均未就绪**；`data/composed/city/济南/`（v2 产物，8/2）gpkg+npz 齐全——**济南 compose 已完成**，S1a 仅剩 forge 重生成 + LP 校验。

#### S1a. 真实城市场景（R 组主结果用）

- **北方小城市**：`data/composed/city/济南/` 已就绪（gpkg+npz）→ forge 重生成 → `data/derived/jinan-small-city-001/`（既有锅炉 + 既有管段 legacy 改造约束，仿 xian-legacy 生成路径）。济南 26 万栋 ≈ 西安一半规模。
- **南方新建**：`composer compose 成都 --greenfield`（现有 chengdu-001 是 retrofit 口径，**需重 compose 为 greenfield**）→ `data/derived/chengdu-new-build-001/`；零既有资产。**注意成都 812K 栋为最大城市，compose OPTICS ~3–4h（`sbatch_compose_v2.sh` 注释实测）**。
- 每个场景走既有四步：compose（济南跳过）→ forge 重生成 → 投资 LP 校验 → 全季运行 LP 冒烟（1 个 ε 点）。

#### S1b. 虚拟场景生成器（C 组对比实验用）

**设计**：`scripts/virtual_scenario_gen.py`——基于 composer 虚拟城市管线（`data/composed/virtual/`，复用 2026-07-28-virtual-city-design + 2026-08-01-virtual-legacy-network-design）参数化生成多档虚拟场景：

| 档位 | 用途 | 规格 |
|---|---|---|
| virtual-small | C1/C6 单场景对比（已有 virtual-small-001） | Z=1–5 |
| virtual-medium | C1/C3/C6 基准对比 | Z=5–10 |
| virtual-sweep-{N} | C2 尺度律 N=5/10/15/20/30/50 | 仅变热源数 N，其余固定 |
| virtual-loop-{K} | C7 相变 K\* 扫描 | 仅变内环数 K |

关键要求：**同一档位内只变目标参数（N/K），其余全部固定**——这是尺度律/相变实验的控制变量前提，真实城市做不到。

**验证**：S1a 两场景投资 LP **冒烟可行即可**（54-zone 级投资 LP 实测 ≥4174s——"<20s"验收仅对小区成立，验收标准须按 zone 数分档：≤13-zone <20s / 54-zone <2h 内出解）；全季运行 LP 冒烟（1 个 ε 点，注意 54-zone 全季实测 ~55min/ε 且 8/11 曾 infeasible，冒烟含诊断确认）；`meta.id` 与文件名一致（CLAUDE.md 场景 404 陷阱）。S1b 生成器幂等（同参数同输出）、档位间仅目标参数不同（脚本断言）。

### S2. 出图管线：`make_deliverable_figures.py` 扩展（主结果 6+4 幅图）

**现状**：`scripts/make_deliverable_figures.py` 已 616 行实现 7 张旧 demo 图，输出 `docs/deliverables/figures/` 且消费报告表格数字——**非骨架**。S2 须先定：旧 7 张保留/迁移策略 + 输出路径统一（`reports/figures/` vs `docs/deliverables/figures/`）；叙事策略 §9 必出图缺极寒日验证图、典型日调度、负荷持续曲线、三场景容量配置柱状图、Sankey、源荷热力图。

**设计**：以 `data/derived/<scenario>/` 下的 JSON 产物（investment/operation 结果）为输入，输出 PNG 到 `reports/figures/`：

| 图 | 输入 | 输出文件名 |
|---|---|---|
| 极寒日验证图（3 天寒潮堆叠 + 室温 18/22°C 线） | operation 逐时结果，自动检测全季最冷 72h | `fig_cold_snap.png` |
| 典型日调度堆叠（3–4 张并排 + 峰谷电价背景） | k-medoids medoid 日索引 | `fig_typical_days.png` |
| 负荷持续曲线（8760h 降序 + 峰值/基荷/储热削峰标注） | 逐时负荷 | `fig_load_duration.png` |
| 三场景容量配置对比柱状图 | 三场景 investment 结果 | `fig_capacity_compare.png` |
| SOC 全季时序 + 舒适度分布直方图 | operation 结果 | `fig_soc_comfort.png` |
| Sankey 能流图 | 年聚合能流 | `fig_sankey.png` |
| 源-荷匹配热力图（dual value） | LP 对偶输出 | `fig_stress_heatmap.png` |
| Pareto 前沿 + 膝点 + MAC 曲线 | 20 ε 点结果 | `fig_pareto_mac.png` |

**验证**：每幅图纯函数化（数据 → figure 对象），pytest 断言 figure 类型 + 数据列存在；冒烟生成全部 PNG 非空。

### C1. Benchmark 峰值设计法（权重 40%，已有雏形需补）

**现状**：`scripts/peak_design_baseline.py` 已有 + `data/derived/peak_design_comparison.json` 产物存在（旧口径）。

**设计**：扩展输出五维指标（与叙事策略 §9.1 图 2 对齐）：投资 / 碳排 / 峰值容量 / 新能源消纳 / 可靠性（室温合规率），基准 = 传统峰值设计法（100），输出 `benchmark_radar.json`（五维数值 + 场景标签），供前端 Recharts Radar 或 matplotlib 出图。

**场景**：虚拟场景（virtual-small / virtual-medium 两档，控制变量——同一城市同一负荷，只换"定容方法"这个变量）。

**验证**：JSON schema 断言五维字段齐全；两档虚拟场景各出一份。

### C2. LP vs MILP 尺度律（N\*，相变实验 1）

**现状**：`scripts/empirical_gap.py` 是 2-zone×24h 合成调度问题（MILP-LP 紧性雏形）——**与 virtual-sweep 无关，"扩展"实为重写**（审查确认）。另注意：s1 注释揭示 HiGHS 不支持 `pyo.SOSConstraint`，二进制等价 B&B 滞留根节点——**MILP 口径须与生产路径（定径不动点 SLP）对齐**，避免造出不真实的"MILP 很慢"。

**设计**：重写 `scripts/scaling_law_invest.py`——N=5/10/15/20/30/50 扫描（S1b `virtual-sweep-{N}` 系列，固定负荷/管网参数，只变热源数），LP+SOS2 vs MILP 各记录求解时间 + 目标值差，输出 `scaling_law_invest.json`（含双对数斜率 k）。定位 N\*（MILP 时间爆点）回填叙事策略 §0.2 阈值表。

**验证**：MILP 侧用小场景（I≤8）跑通即可；N≥16 MILP 超时（>60s）记为"不可行"不阻塞；结果 JSON schema 断言。

### C3. k-medoids vs k-means（K 肘部，P0-2 对齐）

**现状**：聚类实现已存在（`thermanexus/data/clustering.py` 或 forge 侧），无对比脚本。

**设计**：`scripts/clustering_compare.py`——K=6/12/18/24 双算法，指标：轮廓系数 / 类内距离 / CPU 时间；并用全季 LP 对比典型日 LP 量化精度损失（黄金标准 = 该场景全季 3648h）。

**场景**：虚拟场景（virtual-medium，无真实数据噪声干扰方法学对比）；补充 xian-54-001 真实数据一份（论证"结论不受数据源影响"）。

**验证**：K=12 精度损失 <3%（设计①版预期），数据点可画肘部曲线。

### C5. NN vs LP MPC 对比（P1-1 对齐）——例外：用真实城市

**现状**：b1（wuhan 48h 闭环锚）已跑；`models/load_forecast.onnx` 就绪（重训产物，基于 xian/wuhan 真实数据）。

**设计**：`scripts/mpc_mode_compare.py`——同一场景（wuhan-001 或 xian 小口径）48h 闭环，LP 模式 vs NN 模式（TFT+ResMLP+Projection LP），指标：单步耗时（ms）/ 48h 总成本差 % / 约束违反次数，输出 `mpc_compare.json`（双 Y 轴对比图**延后至 mpc_policy.onnx 就绪后**，F1 统一出图阶段消费本 JSON 产出）。

**场景说明（用户原则的例外）**：本实验对比的是"两种 MPC 模式"而非场景变量，且 NN 模型在真实城市数据上训练（虚拟场景输入分布不匹配 TFT 特征域、需重训）——用真实城市（wuhan-001）保留对比有效性，b1 锚点直接复用。

**验证**：NN 单步 <15ms、成本差 <2%、零违反（叙事策略 §4 预期）。

### C6. 敏感性 sweep（P1-2 对齐，独立实现）

**现状**：`s1_calibration_grid.py` 是 zone×K 求解性能标定（timeout 1800/7200s），**与经济参数敏感性无关**（审查确认）——不复用，独立实现。

**设计**：`scripts/sensitivity_sweep.py`——单变量扰动：煤价 ±30% / 气价 ±30% / 碳价 0/60/100/300/500 / 需求 ±10%/±20% / 折现率 3–10%，输出 `sensitivity_tornado.json`（LCOH 变化 + 最优装机变化，Tornado 图数据）。

**场景**：virtual-medium（对比实验，控制变量——同一场景只动一个参数）+ xian-54-001 真实城市一份（Tornado 进报告时用真实数字更可信；两者趋势应一致，互相印证）。

**验证**：碳价是最敏感参数（设计①版预期），各扰动独立可回溯。

### C7. 相变实验 2/3（L\* / δ\*，可选低优先）

> 符号注记（审查建议）：聚类数用 K（C3），内环数改用 **L**——避免 K 符号冲突（叙事策略 §0.2 原表用 K\* 指内环数，报告撰写时统一改 L）。

**设计**：
- L\*：层级化 vs 全连通网络分解，L=0/2/4/6/8/10 内环数（S1b `virtual-loop-{L}` 系列），记录水力偏差 + 求解时间（`scaling_law_op.json`）。
- δ\*：对负荷注入噪声 σ=1/3/5/10/15%（MAPE），测 NN 模式被 Projection LP 拒绝/回退率（`scaling_law_mpc.json`；噪声注入作用于 wuhan-001 真实负荷，NN 域匹配）。

**验证**：K>4 分解误差超阈值、MAPE>5% 回退率上升的定性趋势成立即可（叙事点缀，不追求精确拐点）。

## 4. 依赖与实施顺序

```
S1a 真实城市（济南 compose + 成都 greenfield）──→ R1 端到端（实验计划 spec）──→ S2 出图管线
S1b 虚拟场景生成器 ──→ C1/C2/C3/C6/C7（控制变量前提）
C5 直接用 wuhan-001（无需场景工作，可最早并行）
```

1. **S1a**（阻塞 R1，最高优先；compose 每城 ~86min，SLURM 并行提交济南 + 成都）
2. **S1b 虚拟生成器**（C 组前置，脚本一次写好，档位批量生成）
3. **C5**（无场景依赖，立即并行）
4. **C1**（权重 40%，virtual-small 已存在，最快出对比图）
5. **S2** 出图管线（R1 输出后立即出图）
6. **C6 → C2 → C3**（并行可排）
7. **C7**（时间富余再排）

## 5. 验证标准（汇总）

- 每个新脚本：**TDD**——纯函数（数据 → 指标/图）先写 pytest，再实现；冒烟跑通（小规模输入）。
- 输出全部为 schema 固定的 JSON（供出图与报告引用），路径 `data/derived/*.json`。
- 不新增第三方依赖；`ruff check` + `mypy --strict` 通过（脚本进 `scripts/` 按项目惯例）。
- scripts/ 整体 81 个既有 ruff error（历史脚本，本批不修，新文件全绿）。
- 大计算量步骤（全季 LP、多场景）走 SLURM（`sbatch`），调试冒烟可直跑（单场景小步）。

## 6. 待决问题

1. ~~小城市/南方场景用真实城市还是虚拟？~~ **已定（用户 2026-08-13）**：对比实验用虚拟场景，主结果用真实城市。
2. C4（ε-约束 vs NSGA-II）是否实施？——叙事策略已有 D1 反例 + 定性论证，实施价值低；默认**不做**，保留报告引用路径。
3. C7 三阈值实验是否全做？——N\*（C2 已含）必做；K\*/δ\* 视时间。
4. 成都 greenfield 重 compose 的可行性——现有 chengdu-001 是 retrofit 口径；若重 compose 数据源不支持 greenfield，回退：南方新建用虚拟场景（对比/展示口径标注），或改用其他南方城市（长沙/南昌，夏热冬冷）。
