# 传统方案全流程对照实验（P1-5）+ 实验迁入 orchestration/experiments/ 设计

> 日期：2026-08-16（v2：subagent 审查修正——陈旧键过滤、D 格排放来源、份额 0.1 总量、既有容量口径、B 格储热置零、infeasible 三来源、迁移清单补全 14 脚本 + test 同步）
> 状态：待用户审阅
> 关联：`reports/260816/实验计划v2-虚拟场景主战场-报告.md`（终局版，424 行）

## 1. 背景与动机

赛题（`ref/topic/CP-202611…比赛方案.md`）点名批判"长期沿用的基于静态指标与总量平衡的传统规划方法"，主张从"经验定性"向"数据定量"范式转型；评分点 3（结果可视化与分析深度，15 分）明确**鼓励多方案对比分析**。讲座（`ref/lecture/从规模扩张到系统重构-胡景童.md`）给出传统规划流程：先定热负荷 → 定热源（定种类、定装机量）→ 搭网 → 算经济性；现状 97% 化石供热、50%+ 热电联产、锅炉房为主。

**用户裁定（本设计的核心前提）**：传统方案对照**不是技术新旧对比**——传统方案同样允许新热源（热泵/余热/储热）。差异在**规划方法论**：

| 传统 | 我们 |
|---|---|
| 总量平衡（无时序概念） | 时序匹配（典型日/负荷持续曲线） |
| 独立定容（每源各定各的，互不联合） | 联合决策（源×储×网同时优化） |
| 经验外推（面积热指标/热化系数/裕量） | 物理内推（逐时物理负荷曲线、2R1C） |
| — | 数字孪生（MPC 闭环仿真验证） |

## 2. 现状审计（已有基准）

| 基准 | 覆盖层 | 状态 |
|---|---|---|
| P1-3 merit-order 调度基准（`thermanexus/optimization/benchmarks.py` + `scripts/experiments/baseline_compare.py`） | 运行侧（LP 定容 + 传统调度） | ✅ 已进 v2 报告 §5.3 |
| B2 do-nothing 财务基准（`scripts/experiments/financial_compare.py`） | 投资侧（不改造） | ✅ 已进 v2 报告 §6.5 |
| 峰值设计法（`scripts/peak_design_baseline.py`，峰值×1.15，GB 50736） | 定容侧 | ⚠️ 跑旧档（virtual-small-001/medium-001），未进报告 |
| reuse vs greenfield（`scripts/experiments/reuse_greenfield.py`） | 利旧侧 | ⚠️ 脚本存在，未进报告 |

**缺口**：没有一整套"传统方案"全流程对照（静态定容 + 传统运行组合而成的"业务照旧"锚点）。

## 3. 实验规格（P1-5 传统全流程方案对照）

### 3.1 传统方案定义（四环节 vs 我们）

| 环节 | 传统方案（基准锚点） | 我们的方案 |
|---|---|---|
| 负荷取值 | 静态设计热负荷（`building_stats.design_heat_load_kW`，面积×热指标，经验外推） | 逐时物理负荷曲线 |
| 定容 | 最终总装机 = Σ zone 设计热负荷 × **1.15**（GB 50736 裕量，总量平衡）；份额独立分配：coal_chp **0.6**（热化系数惯例）/ gas_boiler **0.3**（调峰惯例）/ **剩余 0.1 总量**均分给其余启用源（经验外推）；**不配储热**（总量平衡法无时序概念）。**既有容量口径**：最终装机含既有（利旧扩容语义，与 LP existing_first 一致）——新增 = 最终 − 既有；某源既有已超其份额则该源不新增、缺额转给其余源；CAPEX 只记新增（与 LP sunk-CAPEX 语义一致） | 投资 LP 典型日联合决策（源×储×网） |
| 运行 | **双运行**：A 格 merit-order（`run_persistence_benchmark`，纯传统）+ B 格同一容量跑全季运行 LP（中间格） | 全季运行 LP + MPC |
| 指标 | 年化投资（CAPEX × `_capex_annualised`）/ 运行成本 / LCOH / 排放 tCO₂ / 排放强度 / 需求满足率（A 格）/ 室温合规（B 格 C7） | 同左 |

### 3.2 归因矩阵（A/B/C/D 四格）

| | merit-order 运行 | LP 优化运行 |
|---|---|---|
| **传统定容** | **A** 传统全流程（本实验产出） | **B** 传统定容 + 优化运行（本实验产出） |
| **LP 优化定容** | **C** ≈ 现有 P1-3（读 `baseline_{tier}/result.json`） | **D** 我们的方案（读 `operation_result.json`） |

增量解读：B−A = 调度优化价值（同容量只换运行）；C−A = 定容优化价值（同运行只换定容）；D−A = 总价值。

**D 格数据来源**：cost = `operation_result.json` 的 `objective_cny`；emission = `baseline_{tier}/result.json` 的 `lp.emission_tco2`（P1-3 LP 侧同解口径：同投资解 + 同全季 op LP + emission_expr 求值）。两字段缺任一时，实验内**抛 RuntimeError 并提示先跑 P1-3**（实施裁定：op 模型不保留、无法事后重算 emission_expr——原 spec 的"重算兜底"不可行，修订为响铃报错，2026-08-17 最终审查确认）。

### 3.3 已核实的口径基础

- 三档 scenario.json 均含 `building_stats.designHeatLoadKw`（键 `zone_<id>`，值 kW）
- **陈旧键警示（审查发现）**：building_stats 键数可能多于 zones——north 8 键 vs 5 zones（zone_5..7 陈旧）、smallcity 4 键 vs 3 zones。定容前**必须按 `spatial.zones` 过滤**，否则 north Σ 会放大 ~56%（1801 而非 1151 MW）
- 静态设计热负荷总和（已过滤）vs LP 动态峰值差仅 ~3%（north 1151 vs 1183 MW；smallcity 372 vs 383；south 610 vs 622 MW）——静态定容可行且与优化方案口径可比
- 三档均含 coal_chp + gas_boiler（份额规则适用）
- siting 仅限制 3 类源（solar/water_source_hp/waste_heat，`_capacity.py:56-63`），coal/gas/biomass/air_source_hp 不受限——"份额转移"仅对这 3 类有意义

### 3.4 实现要点与风险检查点

- 定容纯函数：最终装机 = 既有 + 新增，新增按份额分配到各 zone（zone 新增 = zone 设计负荷 × 1.15 × 份额 − zone 既有对应源）；容量只落该 zone `siting` 允许的源；份额源在 zone 不可用 → 份额转给该 zone 其他可用源
- 运行 LP 不 enforce `max_capacity_mw`（优化约束，非物理限制——`_capacity.py:83-87` 仅 x_new 设 ub，x_capacity 是固定 Param），传统容量作为 Param 注入无上界问题
- **B 格储热显式置零**（审查发现）：`fix_storage` 在 storage_capacities 缺键时保留目录静态储热容量（operation.py:58-86）——B 格必须显式传全零 storage 容量，否则储热悄悄参与
- **infeasible 三来源**（如实记录 status，不伪造）：
  1. C6 温度可行性（热泵严寒期不可用）——分配后校验各 zone 温度可行源总容量 ≥ zone 峰值
  2. `pipe_flow` 管容硬约束（OPERATION_CONSTRAINTS 含）——传统容量更大可能突破投资定径管容
  3. C18 换热站容量
- 输出：`data/derived/experiments/traditional_{tier}/result.json` + `meta.json`（A/B 两格 + 四格归因合成块），三档 SLURM 数组作业

## 4. 实验迁入 orchestration/experiments/

**范围（用户裁定：全部迁入）**：

```
orchestration/experiments/
├── __init__.py            # 导出清单
├── __main__.py            # python -m orchestration.experiments <name> [args] 统一入口
├── _common.py             # 共享：scenario 加载、result/meta.json 落盘契约
├── baseline_compare.py    # ← scripts/experiments/（8 个全迁）
├── pareto_sweep.py
├── carbon_sweep.py
├── exergy_compare.py
├── financial_compare.py
├── screening_compare.py
├── reuse_greenfield.py
├── collect_results.py
├── clustering_compare.py  # ← scripts/ 根级（P0-2 聚类）
├── scaling_law_invest.py  # ← scripts/ 根级（P0-4 尺度律）
├── sensitivity_sweep.py   # ← scripts/ 根级（P1-2 灵敏度）
├── mpc_mode_compare.py    # ← scripts/ 根级（P1-1 MPC）
├── peak_design.py         # ← scripts/ 根级（C1 五维雷达）；标注 legacy——其
│                          #   "动态峰值×1.15 均分"口径被 P1-5 取代
├── run_r1_end_to_end.py   # ← scripts/ 根级（批次 5 三真实城市验收链）
└── traditional_scheme.py  # ★ 新：P1-5 传统全流程对照
```

**迁入清单 = 14 个实验脚本**（scripts/experiments/ 8 + 根级实验 6：clustering_compare / scaling_law_invest / sensitivity_sweep / mpc_mode_compare / peak_design / run_r1_end_to_end）。**留在 scripts/ 的工具类**（非实验本体）：`virtual_scenario_gen.py`（场景生成，b0）、`make_deliverable_figures.py`（图集管线，b4）、`_diag_*`/`_tmp_*`/验证类（b1-wuhan48、b2-legacy-verify 等）。

迁移规则：
- 依赖合规：orchestration/ 允许 import thermanexus/thermasim/contracts（架构硬规则无冲突）
- 去掉各脚本的 `sys.path` hack，改包内正常导入
- `result.json`/`meta.json` 落盘契约不变 → collect_results 与报告数据链零影响
- 每模块保留 argparse；`__main__.py` 子命令分发
- `scripts/sbatch_exp_*.sbatch` 中路径全部改 `python -m orchestration.experiments.<name>`
- **测试同步（审查发现）**：`tests/test_scripts/` 11 文件 `from scripts.experiments.X import` + `test_peak_design_baseline.py` 的 import 全部改 `orchestration.experiments.X`；orchestration/api、core 零引用（已核实），`orchestration/tests/test_evaluation.py:101` 引 scripts.evaluate_plan 不在迁移名单，零影响
- 根 CLAUDE.md 架构图补 orchestration/experiments；orchestration/CLAUDE.md 同步
- 版本 bump 0.1.52 → 0.1.53

## 5. 测试

- `tests/test_traditional_scheme.py`：定容份额纯函数单测（最终装机 = 既有 + 新增；Σ新增 = 1.15×设计负荷 − 既有；CHP 0.6/锅炉 0.3/剩余 0.1 总量均分；siting 转移；无 CHP 场景回退；既有超份额转移）、B 格储热显式置零、归因合成块（含 D 格 emission 兜底）、小规模 smoke
- 迁移后：`tests/test_scripts/` 11 文件 + `test_peak_design_baseline.py` import 同步改 `orchestration.experiments`；全套件 pytest 回归（现 2489 passed / 3 预存失败）
- 各迁移模块 smoke run 验证导入与契约（--k 小或 dry-run）

## 6. 交付顺序（用户认可）

1. **新实验先行**：traditional_scheme.py（TDD）→ 三档 SLURM 数组作业
2. **迁移并行**：8+3 脚本迁入 + sbatch 同步 + CLAUDE.md（可与 SLURM 作业并行，subagent 分工）
3. **报告收尾**：v2 报告新增 P1-5 章节 + `fig_traditional_scheme.png`（四格归因瀑布）+ 数据清单 + 口径注记（静态定容、储热不配、A/B 格合规口径差异）

## 7. 实施方式（用户指定）

- git worktree 隔离（feature 分支）
- subagent-driven development（独立任务并行）
