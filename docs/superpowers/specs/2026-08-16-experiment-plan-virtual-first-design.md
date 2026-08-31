# 实验计划 v2：虚拟场景主战场 + 三真实城市验收（实验组 10 实验全量覆盖）

> Status: **Design（待审阅）** · Date: 2026-08-16 · 上游：线上实验设计（实验组 10 实验 P0-P2）、2026-08-13-experiment-plan-design（场景策略演进）、HANDOFF（8/16 00:23，武汉验收阻塞中）

## 1. 背景与目标

赛题交付（9/15）需要完整的实验支撑：实验组设计的 10 个实验（P0×4 核心 + P1×4 支撑 + P2×2 补充）全量覆盖。用户决策（2026-08-16 确认）将场景策略从 8/13 版的"主结果=真实城市、对比=虚拟"演进为：

**所有实验跑在虚拟场景（控制变量干净），真实城市（wuhan/xian-54/jinan）做最终验收。**

动机：虚拟场景可参数化复现（答辩可复算）、三大竞赛场景控制变量可比；真实城市做可信度背书。8/13 spec 的 C2/C3/C5/C6 脚本已实现（`clustering_compare.py`/`scaling_law_invest.py`/`mpc_mode_compare.py`/`sensitivity_sweep.py`），本计划复用并补全 P0-3/P1-3/P1-4 三个缺失 runner。

## 2. 决策记录（2026-08-16 用户确认）

| # | 决策 | 选择 |
|---|---|---|
| D1 | 实验范围 | **10 个实验全跑**（P0+P1+P2） |
| D2 | 虚拟场景 | **生成三档**（北大型 152 天 / 中小城 120 天 / 南方新建 65 天），对应三大竞赛场景 |
| D3 | 真实城市验收 | **三城市**：wuhan-001 / xian-54-001 / jinan-small-city-001 |
| D4 | 制冷段 | **虚拟只供暖季**；制冷能力仅在武汉真实验收展示 |
| D5 | 组织方式 | **方案 B**：依赖/并行拓扑批处理（SLURM 数组作业），汇总层补偿报告叙事 |
| D6 | 武汉闭环修复 | **不在本计划**——B 方案（demand.py 内热 sf 对齐 occupancy_curve）由 HANDOFF 线并行推进，验收批次等待其绿 |

## 3. 范围边界（明确不做）

- **不做 NSGA-II / RL / TOPSIS 实验**（实验设计_0721 作废）——沿用 8/13 spec §2 决策。
- **不做制冷段虚拟实验**（D4）——制冷章节数据完全来自武汉验收。
- **不做真实 NWP 接入实验**（P2 延后，沿用 8/13 spec）。
- **不新增第三方依赖**。
- **B 方案修复本身不在本 spec**（D6）——但验收批次（§8）的进度依赖它。
- **不迁移已有脚本的落盘格式**——C2/C3/C5/C6 保持现状，仅新写脚本执行统一契约。

## 4. 三档虚拟场景（批次 0）

扩展 `virtual_scenario_gen.py`（沿用其 JSON 层参数化模式：composer virtual → forge 重放 → `apply_spec()` 施加控制变量），新增三档：

| 场景 ID | 竞赛场景 | 供暖季（`temporal.heating_season`） | zones | 热源 | 既有容量 |
|---|---|---|---|---|---|
| `virtual-north-001` | 北方大型存量转型 | 11-01 → 03-31（151 天，对齐 xian 口径） | 5 | 7 种 | coal_chp 300MW + gas_boiler 200MW |
| `virtual-smallcity-001` | 中小城清洁替代 | 11-01 → 02-28（120 天） | 3 | 4 种 | gas_boiler 100MW |
| `virtual-south-001` | 南方新建 | 12-01 → 02-28（90 天，对齐 wuhan 口径） | 4 | 4 种 | 无（新建） |

- 供暖季窗口字段：`temporal.heating_season.{start,end}`（contracts/scenario.py:756-789），可直接设置，无注入歧义。天数取字段实际值（151/120/90，对齐现有 xian/wuhan 真实口径——实验组附录的 152/65 与任何 start/end 组合均不符，按字段为准）。
- **既有容量注入点（subagent 核实）**：`spatial.zones[].existing_sources: {tech: MW}` + `optimization.existing_first: true`（默认 false；`investment.py:551-561` 施以 x_new ≥ zone.existing_sources + sunk-CAPEX 记账）。**不是** `technologies.sources`（其 `is_existing` 只供 legacy 网络/管材复用，非容量下限）。`apply_spec()` 写这两个字段；`jinan-small-city-001` 已携带此结构可作模板。
- 档位基座：north（5 zones）需用 medium preset 基座（small 4-zone 基座受 `recommended_max_zones` 封顶）；`_base_composer_for` 需路由新档 ID。south/smallcity 可用 small 基座。
- 每档生成后 `--verify-lp` 可行性校验，`meta.description` 标注竞赛场景归属与档位参数。
- 输出：`data/derived/{virtual-north-001, virtual-smallcity-001, virtual-south-001}/scenario.json`。
- **清理**：`data/derived/virtual-medium-001/` 当前是空目录（无 scenario.json），C3/C6 默认场景会崩——批次 0 一并清理。

## 5. 实验矩阵与并行批次

| 批次 | 实验 | 脚本 | 场景 | 状态 |
|---|---|---|---|---|
| **0** | 三档虚拟场景生成 + verify-lp | `virtual_scenario_gen.py` 扩展 | — | 改 |
| **1**（选型） | P0-2 k-medoids vs k-means（K 肘部） | `clustering_compare.py`（C3，`--scenario` 已参数化） | ×3 档 | 复用 |
| **1** | P0-4 LP+SOS2 vs MILP 尺度律 | `scaling_law_invest.py`（C2） | **`virtual-sweep-{N}` 场景族**（自生成，无场景参数，1 job） | 复用 |
| **1** | P0-3 ε-约束 Pareto + Knee Point | **新写** `scripts/experiments/pareto_sweep.py` | ×3 档 | 新写 |
| **2**（主实验） | P0-1 三场景端到端 | `run_r1_end_to_end.py`（`--scenario` 已支持） | ×3 档 | 复用 |
| **2** | P1-2 灵敏度 sweep | `sensitivity_sweep.py`（C6，`--scenario` 已参数化） | ×3 档 | 复用 |
| **2** | P1-3 LP vs 持续性基准 | **新写** `scripts/experiments/baseline_compare.py` | ×3 档 | 新写 |
| **2** | P1-4 exergy 级联开关 | **新写** `scripts/experiments/exergy_compare.py` | ×3 档 | 新写 |
| **3**（MPC） | P1-1 NN+ProjLP vs LP MPC | `mpc_mode_compare.py`（C5，`--city` 已参数化） | ×3 档 + **wuhan-001** | 复用；依赖批次 2 投资容量解 |
| **4**（收尾） | P2-1/P2-2 核对 | C2/C3 产物核对 | — | 复用 |
| **4** | 统一出图 | `make_deliverable_figures.py` | — | 复用 |
| **5**（验收） | 三真实城市端到端 + 闭环 | 验收链（§8） | 真实 | 等待 D6 绿 |

依赖：批次 1（选型结论 K 值/ε 网格/LP 范式）→ 批次 2 的 P0-1 固定参数；批次 2 投资容量解 → 批次 3。批次间不做 sbatch `--dependency` 硬链（避免队列长时占用），改为提交前校验前置产物存在。**注意**：`run_mpc_closed_loop_pipeline` 在投资解缺失时会惰性自解（planning.py:1543）——批次 3 需在提交时确认批次 2 产物已就绪，否则口径漂移（仅一致性风险，无技术阻塞）。**P1-1 NN 域口径**：NN 模型（`load_forecast.onnx`/`mpc_policy.onnx`）为合成阶段训练，虚拟档输入属域外推断——`nn_fallback` 语义保证安全，报告口径注明"NN 加速 30× + 域外回退记录"；wuhan-001 档提供域内验证（8/13 spec C5 同口径）。

## 6. 数据流与结果汇总层

**新写脚本统一落盘**：`data/derived/experiments/{exp}_{scenario}/`：

| 文件 | 内容 |
|---|---|
| `result.json` | 指标表（评估指标列：成本/排放/LCOH/求解时间/合规率等），机器可读 |
| `meta.json` | 实验元数据（变化/固定参数、场景、git commit、wall clock） |
| S2 契约文件 | **直接写 `make_deliverable_figures.py` 消费的 S2 schema**：`operation_result.json` / `typical_days.json` / `energy_flow.json` / `duals.json` / `pareto_front.json` / `investment_result.json`（该脚本没有 `figures.json` 加载器——图表数据契约即 S2 文件，无独立 `figures.json`） |

**关键缺口（subagent 核实）**：`pareto_front.json`（schema `list[{cost, emission, status}]`）当前**全库无生产者**——`pareto_sweep.py` 必须按此 schema 产出，否则批次 4 的 Pareto/MAC 图无数据可画。

**已有脚本保持现状**落盘（`data/derived/*.json`）。

**汇总层**（方案 B 补偿）：新写 `scripts/experiments/collect_results.py`——扫描 `data/derived/experiments/` + 既有产物，输出：

- `data/derived/experiments/experiments_summary.json`——10 实验 × 3 档 × 关键指标总表
- `data/derived/experiments/report_tables/`——按报告章节组织的 Markdown 表格

**报告章节映射**（汇总层内置）：P0-2→聚类选型；P0-3→定容方法；P0-4→求解范式；P0-1→端到端方案；P1-1→MPC 加速；P1-2→灵敏度；P1-3→调度基准；P1-4→能质匹配。

## 7. 新写脚本定义（3 个）

| 脚本 | 实验 | 复用 | 契约 |
|---|---|---|---|
| `scripts/experiments/pareto_sweep.py` | P0-3 | `run_epsilon_constraint`（`optimization/pareto.py`，n_points=20）+ `filter_pareto_set` + `decision.py::knee_point` + `run_pareto_pipeline`（planning.py:1415，纯函数零 HTTP，可 import） | 场景 + `--n 15` → Pareto 点集 + knee + 各点装机方案；**必须写 `pareto_front.json`（schema `list[{cost, emission, status}]`，S2 消费）** |
| `scripts/experiments/baseline_compare.py` | P1-3 | `run_operation_pipeline`（LP 侧）；贪心出清基准（按可变成本排序，无爬坡/储热约束）自行实现 | 场景 → 成本差%/排放差%/负载缺额次数，同容量同需求 |
| `scripts/experiments/exergy_compare.py` | P1-4 | C14 cascade 约束开关（`constraints/_cascade.py`）+ `analysis/exergy.py`（`exergy_efficiency_by_grade/by_tech`） | 场景 → 开/关对比：eta_ex%、高品位占比、成本增量 |

**exergy 约束编号映射**：实验组设计的"exergy 约束（C12）"对应项目 **C14 温度梯级级联**（`_cascade.py`，高品位热源先供高温需求）——项目 C12 是 TCES 高品位门控（`_high_grade.py`）。P1-4 用 C14 做开关（贴近"能质匹配"语义），报告中注明映射。

**P1-4 两个新工作项（subagent 核实）**：
1. **exergy 记账无生产者**：`analysis/exergy.py` 只提供 `exergy_efficiency_by_grade/by_tech` 计算函数，全库无任何模块产出其输入 dict（`exergy_input_*/exergy_output_*`）——`exergy_compare.py` 必须自行构建 grade/tech 级 exergy 输入输出记账（按温度品位分层）。
2. **C14 toggle 机制**：约束列表是模块常量（`investment.py:36` 拷贝 `INVESTMENT_CONSTRAINTS`），无 JSON 开关——开关实现 = 重建修改后的约束列表再组装模型（运行侧同理），脚本内封装。

## 8. 真实城市验收批次（批次 5）

- **触发条件**：B 方案修复绿后启动（D6 并行线）。
- **三城市端到端**：

| 城市 | 方式 | 输出 |
|---|---|---|
| `wuhan-001` | 现有验收链（`sbatch_verify_wuhan_calibration.sbatch`：投资重生成 + 168h 制冷闭环）+ `run_r1_end_to_end.py` | 闭环轨迹 + 契约 JSON（含制冷） |
| `xian-54-001` | `run_r1_end_to_end.py`（默认场景） | 契约 JSON |
| `jinan-small-city-001` | `run_r1_end_to_end.py --scenario jinan-small-city-001` | 契约 JSON |

- **指标**：B1/B4 口径（舒适带命中率）+ 端到端契约 JSON + 求解时间。
- **输出**：`experiments_summary.json` 验收区块。

## 9. 执行顺序与资源编排

```
批次 0（~0.5-1h）:  三档虚拟场景生成（sbatch 或直跑）+ verify-lp + 清理 virtual-medium-001 空目录
批次 1（~1-2h）:    P0-2 ×3 + P0-4（virtual-sweep，自包含）+ P0-3 ×3 —— 并行提交（7 作业）
批次 2（~2-4h）:    P0-1 ×3 + P1-2 ×3 + P1-3 ×3 + P1-4 ×3 —— 并行提交（12 作业）
批次 3（~1h）:      P1-1 ×3（依赖批次 2 容量解就绪）
批次 4（~0.5h）:    P2 核对 + 统一出图
批次 5（~5-8h）:    三真实城市验收（等待 D6 绿后启动，3 作业并行）
```

- 全部大规模步骤走 `sbatch`（单机 SLURM，CLAUDE.md 硬约束）；新脚本先 `virtual-south-001`（最小档）冒烟再全档。
- SLURM 提交一律 `cd "${SLURM_SUBMIT_DIR}"`（spool 陷阱，HANDOFF §2.10）。
- 虚拟档 zone 少（3-5），全季 LP 预估 <15min/档（54-zone 实测 ~55min 的 1/4-1/8）；P0-3 的 ε 点若单点超时按 `--op-timeout` 上限截断，Pareto 过滤容忍个别 infeasible。

## 10. 风险与回退

| 风险 | 影响 | 回退 |
|---|---|---|
| 虚拟场景既有容量注入（existing_sources/existing_first）不生效 | 批次 0 档位差异失真 | 已核实注入点（§4）；`jinan-small-city-001` 模板对照；兜底手工 JSON 注入（scenario 单文件自包含，字段级可控） |
| north 档 5 zones 受 recommended_max_zones 封顶 | 批次 0 north 档位不足 | 用 medium preset 基座（n_buildings 80000 → cap 8）而非 small 基座；`_base_composer_for` 路由新档 ID |
| 武汉验收等待（B 方案） | 批次 5 顺延 | 不影响批次 1-4；报告制冷章节以验收结果为准，最坏回退 B3 夏季充储数据（8/13 spec §6） |
| 虚拟档全季 LP 个别 ε 点 infeasible | P0-3 断点 | 记 infeasible 点（Pareto 过滤，不阻塞其余） |
| NN MPC 在虚拟档为域外推断（合成阶段模型） | P1-1 口径削弱 | `nn_fallback` 安全语义保证可行；报告口径注明"NN 加速 30× + 域外回退记录"；wuhan-001 档提供域内验证 |
| exergy 记账/约束 toggle 无现成实现 | P1-4 工作量低估 | §7 已列两个新工作项（自建 exergy 输入输出记账 + 重建约束列表 toggle） |

## 11. 已解问题与剩余决策

**已核实（subagent review，2026-08-16）**：

1. ✅ 既有容量表达：`spatial.zones[].existing_sources: {tech: MW}` + `optimization.existing_first: true`（非 `technologies.sources`）——见 §4。
2. ✅ C5/C6 场景参数化：`mpc_mode_compare.py --city`、`sensitivity_sweep.py --scenario` 均已参数化，无需扩展。
3. ✅ `run_r1_end_to_end.py` 默认 K=5（line 48），支持 `--k` 传参——批次 2 P0-1 按批次 1 结论显式传 K（预期 12）。

**剩余决策**：

1. P0-1 的 K 值：批次 1 P0-2 确认后取推荐 K（预期 K=12）——若批次 1 结论偏离，端到端按结论调整。
2. P0-3 的 ε 点数：实验组设计 n=15 vs `run_epsilon_constraint` 默认 n=20——批次 1 提交时定（推荐 15，与实验组一致；8/13 spec 曾建议 20 并行，虚拟档全季 LP 快，15/20 均可）。
