# 运行时派生产物（derived from computation）

计算生成的数据目录。每个场景一个子目录，包含场景定义、persistence 缓存、thermasim 桥接设计、多次运行记录。

## 目录结构

```
data/derived/
├── {scenario_id}/                     # ← 一个场景的所有派产物
│   ├── scenario.json                  # 场景定义（seed 锚文件，原 data/composed/{id}.json）
│   ├── sources.json                   # thermasim 桥接：热源设计
│   ├── pipes.json                     # thermasim 桥接：管网设计
│   ├── storage.json                   # thermasim 桥接：储热设计
│   ├── network.json                   # thermasim 桥接：网络设计
│   ├── cache/                         # persistence 缓存（weather/demand/clusters/model_input）
│   │   ├── weather_{hash}.parquet
│   │   ├── demand.npz
│   │   ├── clusters_k{n}.json
│   │   └── model_input.npz
│   └── runs/                          # 多次实验运行记录
│       └── {run_id}/
│           ├── run.json               # 参数快照（种子、时间戳、git commit）
│           ├── investment_result.npz  # 投资 LP 解
│           ├── operation_result.npz   # 运行 LP 解
│           ├── pareto_front.json      # Pareto 前沿
│           ├── mpc_trajectory.npz     # MPC 闭环轨迹
│           └── analysis.json          # 后处理汇总
├── zone_sweep/                        # zone-count sweep 实验（保留）
├── cop_comparison.json                # 横向对比（保留）
├── peak_design_comparison.json        # 横向对比（保留）
└── zone_comparison.json               # 横向对比（保留）
```

## 路径约定

所有路径通过 `thermanexus.api.routes._paths` 模块统一管理：

| 函数 | 返回路径 |
|------|---------|
| `scenario_path(id)` | `data/derived/{id}/scenario.json` |
| `scenario_dir(id)` | `data/derived/{id}/` |
| `cache_dir(id)` | `data/derived/{id}/cache/` |
| `runs_dir(id)` | `data/derived/{id}/runs/` |
| `run_dir(id, run_id)` | `data/derived/{id}/runs/{run_id}/` |

> `THERMANEXUS_CONFIG_DIR` 环境变量可覆盖根目录（默认 `data/derived/`），仅用于测试隔离。

## 数据来源

| 产物 | 生成方 | 消费方 |
|------|--------|--------|
| `scenario.json` | `forge/scenario_builder.py` 或 API `POST /scenario` | `data/pipeline.py`、`thermasim` |
| `cache/` | `thermanexus/data/persistence.py` | `data/pipeline.py`（命中则跳过计算） |
| `sources/pipes/storage/network.json` | `forge/derived_writer.py` | `thermasim/data/derived.py` |
| `runs/{run_id}/` | 各阶段求解器 | 调试/对比/复现 |

## 迁移说明

场景 JSON 从 `data/composed/{scenario_id}.json` 迁移至 `data/derived/{scenario_id}/scenario.json`。
迁移脚本：`scripts/migrate_scenarios.py`（已执行）。

旧 `data/composed/` 不再存储场景 JSON，仅保留 composer 空间产出（`city/{city}/`、`cities.json`）。

## 维护记录（8/5）

### hydraulic_penalty_base_CNY 旧值剥离（4 个城市场景）

0.1.14 之前生成的 `xian-001`、`wuhan-001`、`chengdu-001`、`xian-legacy-001` 场景 JSON
在 `optimization` 段显式固化了旧罚项基数 `"hydraulic_penalty_base_CNY": 10000.0`（8/4 实测
低于投资模型"建设替代"成本 ~1e5 CNY/MW·年，水力反馈环永不收敛）。8/5 已从这 4 个 JSON
剥离该字段——现在继承 `OptimizationConfig` 默认值 1e6（`ScenarioModel.model_validate` 已逐一
校验通过）。经 forge/scenario_builder 或 `POST /scenario` 重新生成将直接产出 1e6，无需手工处理。

### virtual-small-001 管段定径（水力反馈环验收）

`virtual-small-001` 全部 6 条管段原为 DN300（3 m/s、ΔT=30 °C 下 vel_cap 仅 ~26 MW），
成本最优调度跨区传输 158–646 MW，任何再调度都无法收敛。8/5 按无约束峰值传输定径
（目标 vel_cap ≈ 0.80–0.92 × 峰值，ρ=980、cp=4184、v=3.0、ΔT=30）：

| 管段 | 旧 DN | 新 DN | vel_cap (MW) | 无约束峰值 (MW) |
|------|-------|-------|--------------|-----------------|
| 0→1 | 300 | 700 | 142.0 | 157.9 |
| 1→2 | 300 | 900 | 234.8 | 263.2 |
| 0→3 | 300 | 1400 | 568.1 | 401.6 |
| 2→3 | 300 | 1400 | 568.1 | 645.9 |
| 0→2 | 300 | 700 | 142.0 | 178.0 |
| 1→3 | 300 | 1600 | 742.0 | 626.9 |

0→3 与 1→3 超过 0.92 上限：Hardy-Cross 再分流把流量集中到进入 sink zone 的短而粗路径上
（LP 的软约束只约束原始流，无法影响再分流），故按再分流需求定径。验收：iteration 0 红
（0→3 velocity_high）、iteration 1 全绿、is_last=True（LP 10.3 s + 13.2 s，总墙钟 ~24.5 s）。

> ⚠️ **重新生成会丢失定径**：forge/scenario_builder 重建该场景会回到默认管径，
> 需按上表重新应用（数据为 gitignored 派生产物，不在版本库中）。

### chengdu-001 / wuhan-001 管径重生成（backlog #4c 选径落地）

8/5 按 forge 选径路径（`MultiZoneBuilder._build_pipes`，设计负荷 + 经济比摩阻 ≤70 Pa/m +
双指标校核，ΔT=30 K）重定成都/武汉正式场景管径：50/50、29/29 管段端点/长度完全一致，
管径全部由兜底 DN300 改为选径值（备份 `scenario.json.bak-dn300`；新旧逐段明细见
`/tmp/pipe_sizing_compare_20260805.md`）。仅改动 `diameter_mm`，其余字段（含 meta、temporal、
siting、technologies）保持现盘值——草稿构建器会把这些字段漂回默认（retrofit / 12 典型日 /
无 water_source_hp），故未整体重写。

| 城市场景 | 管段数 | 旧 DN | 新 DN 分布 |
|---------|--------|-------|-----------|
| chengdu-001（20 zones） | 50 | 全 300 | DN600×1、DN700×7、DN800×7、DN900×2、DN1000×12、DN1200×21 |
| wuhan-001（13 zones） | 29 | 全 300 | DN400×3、DN450×3、DN500×7、DN600×9、DN700×6、DN800×1 |

> ⚠️ **重新生成会丢失定径与南方新建配置**：forge/scenario_builder 重建会回到兜底 DN300，
> 且把 meta/temporal/siting/technologies 漂回构建器默认（12 典型日、无 water_source_hp 等）。
> 两城 scenario.json 为 gitignored 派生产物，不在版本库中。

### 技术债 backlog（8/5）

1. **C4 加管道热容量硬约束**（x_transfer ≤ vel_cap）——真实城市 LP 需内化管容；当前依赖罚项反馈环。注意：现有成本模型无管道管径项（一次管网造价不在 LP 目标中），故"管道无限大"是最优——硬约束意义是"给定管径下可行性校验"而非管径优化，需先补造价函数（见 #5）
2. **x_transfer 按管实例索引**（现按区对）——支持同区对多管并行（供热工程 §8：热水双管制、长输宜多管制）
3. **流速规范双指标**：DN≥400 → 3.5 m/s；DN<400 → 比摩阻 300 Pa/m（供热工程 §9.6），替换单一 3.0 默认
4. **forge 新建/候选管段按经济比摩阻 30–70 Pa/m 选径**（8/5 职责边界更正：管径是设计决策——设计流量由场景装配决定（源配置/需求/温度制度），归 forge 的 scenario_builder MultiZoneBuilder；composer 仅物化既有管网的真实直径（GIS 有数据时）。现 forge 兜底 default_pipe_diameter_mm: 300 静默填充，应改为比摩阻选径 + 缺数据显式告警）——**前置依赖 #5**。**实施路径（8/5 补充）**：(a) 迁移升级 composer/legacy_generator.py 的 `_required_diameter_mm` 定径逻辑（按段负荷 D=sqrt(4Q/(πcρΔTv)) → 标准 DN 取最小满足）到 forge `_load_pipe_candidates`；(b) 参数按供热工程规范：DN 序列扩展至 1600（附录 9-1），选径用经济比摩阻 30–70 Pa/m、校核双指标（DN≥400 → v≤3.5 m/s；DN<400 → R≤300 Pa/m），替换 legacy 的 v=2.0 m/s、ΔT=25°C 假设；(c) 现状实证：xian/chengdu/wuhan 全部 29-50 管清一色 DN300（forge 兜底产物），重生成场景即得正确管径
5. **随管径的管道造价函数**（8/5 用户确认）：直埋热力管道造价 = 土建（沟槽/回填/路面，与管径弱相关，占 50-70%）+ 材料保温（∝D）——单位输送能力成本随管径增大显著下降（DN300→DN1000 输送能力 11 倍、造价仅 ~2.5 倍）。当前模型 `pipe_replacement_cost_CNY_per_m` 固定值 / `pipe_unit_cost_CNY_per_MW_m` 线性 MW 模型均不反映此规模效应。比摩阻选径与管径经济性分析需先建此函数（供 forge 选径与 LP 管容成本用）

## 维护记录（8/6）

### S2 T3 场景重生成：delta_p_pa 回填落盘（4 城 + virtual-small）

S2 T2 给 `PipeDef` 增加设计压降字段 `delta_p_pa`（spec S2 §3.2），
`ScenarioBuilder.build()` 内部已接 `backfill_pipe_delta_p_pa` 回填钩子（默认口径：
初始管径 v_max 容量流量满流压降，ΔT=75−45=30 K；不可算管段为 null）。本次用 forge
管线整体重生成 4 个正式场景，使落盘 scenario.json 的每根 pipe 带上该字段。

**触发方式**：

```bash
uv run python scripts/regenerate_scenarios_s2.py                # 重生成 + 投资 LP 校验（4 城并行）
uv run python scripts/regenerate_scenarios_s2.py --skip-verify  # 只重生成不跑 LP
uv run python scripts/regenerate_scenarios_s2.py --only-verify  # 只校验现有 JSON
uv run python scripts/regenerate_scenarios_s2.py --city chengdu-001
uv run python scripts/regenerate_scenarios_s2.py --workers 1    # 串行（调试）
uv run python scripts/regenerate_scenarios_s2.py --threads 8    # HiGHS 线程数（默认 8）
```

**分区口径**：composer 现状态（S3 分区改造未做——计划允许"现状分区先做一次"；
S3 完成后二次重生成，届时回填仍自动生效）。脚本逐城对比重生成前后 zones/pipes 数，
不一致即报错退出。

**求解加速（2026-08-06 profiling 结论，重要）**：投资 LP 在 HiGHS 默认 dual
simplex 下呈退化病态——xian/wuhan 单次 LP 实测 15–40 min 级、chengdu 1800s 超时
（旧表即此现象）。经 profiling（`scripts/profile_s2_investment_lp.py` /
`scripts/profile_highs_direct.py`，未提交）：presolve 0s、模型构建 <5s，瓶颈全在
simplex 迭代不收敛（HiGHS 1.14 `simplex_strategy` 语义：1=dual、2=SIP 并行 dual、
3=PAMI、4=primal，primal 亦不收敛）；**`solver=ipm`（内点法）xian iter0 129.8s
即 kOptimal（默认 simplex >15min 未出根）**。脚本校验步骤经
`_patch_solver_factory` 把 appsi_highs `solver` 选项注入为 `ipm`——**仅脚本进程
内生效，不动 thermanexus/ 代码**；生产 /optimize 默认路径未变，后续任务应把 IPM
或数值修复并入 `optimization/solver.py` 默认配置（LP 含 1e9 容量上界 + 1e8 级
SOS2 造价表系数，数值范围 ~2e10，dual simplex 退化根源）。4 城互独立，脚本默认
`--workers 4` 并行，总墙钟 ≈ 最慢单城。

**结果**（zones/pipes 与重生成前一致：13/29、20/50、13/29、4/6；delta_p_pa 全量
回填；solver(s) 为 IPM 求解墙钟）：

| 场景 | zones | pipes | DN 分布 | delta_p_pa 范围 (MPa) | 投资 LP | objective (亿元) | solver(s) |
|------|-------|-------|---------|----------------------|---------|------------------|-----------|
| xian-001 | 13 | 29 | DN1600×29 | 0.50–2.16 | optimal | 428.6 | 248 |
| chengdu-001 | 20 | 50 | DN600×1、DN700×7、DN800×7、DN900×2、DN1000×12、DN1200×21 | 0.59–6.17 | optimal | 35.98 | 512 |
| wuhan-001 | 13 | 29 | DN400×3、DN450×3、DN500×7、DN600×9、DN700×6、DN800×1 | 1.44–8.91 | optimal | 4.77 | 277 |
| virtual-small-001 | 4 | 6 | DN1000×2、DN1200×4 | 0.13–0.36 | optimal | 13.02 | 28 |

（首次重生成于 8/6 16:52 完成；本次 22:59 二次重生成输出与首次一致——zones/pipes/
DN 分布/delta_p_pa 全同，LP objective 与首次一致：xian 428.6 亿、wuhan 4.77 亿、
virtual-small 13.02 亿；chengdu 35.98 亿为本次补齐。）

**与旧场景对比**：zones/pipes 数一致（13/20/13/4）；xian/chengdu/wuhan 的 DN 分布与
8/5 落盘值一致（chengdu/wuhan 8/5 手工选径与 forge 选径重合——forge 已按设计负荷 +
经济比摩阻选径；xian 全 DN1600 为设计负荷超 DN1600 容量钳制到最大标准管径，与旧值
一致）。**virtual-small-001 的 DN 由 8/5 手工无约束峰值定径（DN700–1600）回到 forge
选径（DN1000/1200）**——8/5 记录已预告"重新生成会丢失定径"；若闭环水力反馈收敛性
退化，按 8/5 表格重新定径，或等 S3 二次重生成。xian LP objective 428.6 亿 vs S1
D57 锚 436.4 亿偏差 1.8%（<5%，场景字段漂回构建器默认所致，无需复核说明）。

**delta_p_pa 口径**：ΔP = specific_friction(初始管径 v_max 容量流量)·L（v_max 双指标：
DN≥400 → 3.5 m/s；DN<400 → 比摩阻 300 Pa/m 反解），满流压降、ΔT=30 K。S3 分区后
二次重生成时，若接入投资解（`optimization.solver.invested_pipe_diameters_mm` /
`invested_pipe_peak_flow_mw` 传给 `backfill_pipe_delta_p_pa`）可升级为 w_p 口径
（更贴近实际运行压降）。

> 注：重生成会把 meta/temporal/siting/technologies 漂回构建器默认（12 典型日、
> 无 water_source_hp 等）——与 8/5 记录同口径；后续接入编排层时由
> `POST /scenario` / 编排装配路径维护正式场景。

**并发写坑（8/6 实测）**：主 checkout 的 `tests/test_scenario_builder.py` 三个
`@pytest.mark.integration` 测试（`test_xi_an_end_to_end` 等，仅标记 integration
未标记 slow）会直接写 `data/derived/xian-001/scenario.json`——worktree 经 symlink
共享数据时，主 checkout 侧跑 pytest 会把 xian-001 覆写成主分支（无 T2 回填钩子）
产物（丢 delta_p_pa）。本次 23:07 主 checkout pytest 即触发，23:12 已用脚本恢复。
教训：共享 derived 期间跑主 checkout pytest 前，重生成脚本需重跑；或把该测试标记
补 `slow`（集成 LP 测试本就该 slow）。
