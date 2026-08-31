# 温故知新，筹策可施——基于分层递阶优化的城镇供热源网荷储自适应规划寻优平台

ThermaNexus。2026 挑战杯"揭榜挂帅"，中国建研院（环能科技）发榜。既有大型集中供热系统低碳化改造场景，保留骨干管网。

> 既有管网低碳重构需回答：不拆骨干管网，以何种技术组合与调度策略实现成本最优的清洁替代。本作品构建"容量投资—全季校核—滚动控制"的三阶段闭环：投资层分段LP耦合源网荷储，全季逐时供需匹配，控制层MPC闭环运行。分层递阶优化将求解粒度下沉至楼宇级，㶲梯级利用由可行域约束与成本最小化涌现，ε-约束法生成Pareto前沿权衡成本与排放，约束按需激活以适配三大场景。集成于ThermaNexus规划平台。

## 目标

为供热系统低碳改造提供可量化、可比较、可复用的数字化规划工具。三场景：北方大城市改造、北方小城市清洁替代、南方新建。

## 技术路线

纯 LP + 分段线性化 → 两阶段分解（投资 LP + 运行 LP 验证）→ ε-约束 Pareto → MPC 滚动时域闭环。forge/ 离散决策引擎（MILP/启发式/规则/GIS）从空间数据自动生成场景 JSON——管网拓扑、站址选址、范式分类、管径选型——用户可跳过直接手写 JSON。
四个特色能力：电厂灵活性改造、跨季节储热（PTES/BTES/ATES/TCES）、碳捕集、建筑热产消者（均由 config 开关激活，不修改核心约束代码）。2026-07 新增换热站/二级网建模与利旧匹配评分（C18 + 四维 reuse 评分），支撑"保留骨干管网"叙事。2026-08 依据《供热工程》为 composer 逐栋建筑补充 24 项热工/末端/时段/水力学参数（gpkg 39 列 + meta building_stats zone 聚合），thermasim 2R1C 接入 occupancy 时变内热与 DHW 小时负荷（seed 确定性曲线重建），仿真精度真正下沉楼宇级；优化层预留接入点（LP 公式未动）。
双神经网络加速：TFT（~5M，72h→48h 负荷预测，pytorch-forecasting）+ ResMLP（~10.6M，调度策略，纯 PyTorch），LP 生成训练数据，ONNX 导出服务端推理（<15ms），LP-mode MPC（<0.5s）为始终可用的后备。训练代码已在 `control/forecast.py`（TFT）和 `control/train.py`（ResMLP）中实装，超参配置在 `data/config/training.yaml`。全部计算在服务端完成，浏览器仅展示与交互。

## 架构

```
frontend/ (Next.js + TypeScript) → HTTP → orchestration/api/ (FastAPI :8002) → orchestration/core/ + thermanexus/ (Pyomo + HiGHS + PyTorch) → contracts/ (Pydantic 契约)
                                                                                                   ↕ 进程内组合（零 HTTP）
thermasim/ (仿真纯库) ─────────────────────────────────────────────────────────── composer/ (GeoPackage 数据管线)
```

**依赖规则**：`contracts/` 零内部依赖（纯 Pydantic），被 thermanexus、thermasim、composer 三方共享；`thermanexus/` 零 web 依赖；`orchestration/` 为顶级编排层（唯一后端服务 :8002），`orchestration/api/` 为薄 HTTP 封装，不含业务逻辑；`thermasim/` 与 `thermanexus/` 零相互 imports，由 orchestration 进程内组合（零 HTTP）；`frontend/` 仅通过 HTTP 访问唯一后端。全部计算（LP 求解、ONNX 推理）在 FastAPI 后端完成，浏览器为展示与交互层。

### 三层设计主线

- **空间分解**：一次环/枝网 + 二次枝网的分层结构 → 求解粒度下沉至楼宇级。递归聚合-解聚模式：BuildingNode（叶）→ TreeAggregate → GraphAggregate，每层向上暴露 `NodeResponse` 协议，父节点不感知子节点内部拓扑。
- **时间闭环**：投资 LP（k-medoids 典型日，6-12 天）→ 运行 LP（全时序 3624h 校验）→ MPC（48h 预测窗口，6h 控制步长），证明规划方案在 imperfect forecast 下的可执行性。
- **数字交付**：同一 thermanexus 引擎同时驱动生产（FastAPI → HiGHS）和演示（Next.js → ONNX Runtime Web + WebGPU），无 mock 数据。

### 核心库包级依赖

```
contracts/       ← 零内部依赖（纯 Pydantic：scenario, physical, model_input, mpc, archetypes, boundary）
  ↓               被 thermanexus + thermasim + composer 三方消费
thermanexus/     ← 依赖 contracts/
  ├── physics/       ← 仅 contracts/（building, heat_source, storage, network, distribution, piecewise, capture_unit）
  ├── data/          ← contracts/ + physics/（weather, demand, demand_source, clustering, pipeline, persistence, calibration, io）
  ├── analysis/      ← contracts/（economics, emissions, metrics, sensitivity, quality, exergy, explain, decision, capture）
  ├── optimization/  ← contracts/ + physics/（investment, operation, objectives, solver, pareto, constraints/）
  ├── forge/         ← contracts/ + physics/ + data/（topology*, siting*, classification, pipe_sizing, diagnostics, hydraulic_checker, spatial_clustering）
  ├── control/       ← optimization/ + physics/ + contracts/（mpc, projection, forecast, train）
  └── visualization/ ← analysis/（matplotlib，脚本用，非 app 使用）

thermasim/   ← 仅 contracts/ + NumPy（纯库，零 HTTP；与 thermanexus/ 零相互 imports）
composer/    ← contracts/（physical.py + schedule.py 纯函数）+ geopandas + shapely + scikit-learn（与 thermanexus/thermasim 零 imports）

orchestration/ ← thermanexus/ + thermasim/ + contracts/（顶级编排层：core 零 HTTP，
  │              api 唯一后端 :8002——optimize, pareto, mpc, scenario, simulate, pipeline 等）
```

## 约束体系（C1–C18 + 附加工厂 + 注册表）

`optimization/constraints/` 目录，`@register` 装饰器 + `ConstraintRegistry`，按注册表注入投资 LP / 运行 LP / MPC 各阶段：

| # | 约束 | 适用阶段 | 说明 |
|---|---|---|---|
| C1 | 容量约束 | 全部 | 源容量上下界，改造后最低负荷，读取 siting 空间约束 |
| C2 | 热平衡 | 全部 | 供 = 需 + 网损 + 储充 − 储放 + 碳捕集寄生热 |
| C3 | 储能动态 | 全部 | SOC 递推，5 种储热统一模式（α=1−σ, β=√rte, γ=1/√rte） |
| C4 | 管网约束 | 全部 | 双向管道传输、热损、节点压力平衡、泵功 |
| C5 | 爬坡约束 | 全部 | 改造后爬坡率（若 retrofit 变量存在） |
| C6 | 供温可行性 | 全部 | 供暖曲线 → feasible[I,T] 矩阵；低温直供旁路（≤45°C） |
| C7 | 室内舒适度 | 运行 + MPC | 1R1C 建筑动态，T ∈ [18, 22]°C |
| C8 | 树流约束 | 全部 | 二次辐射树单向流；双源冗余 zone 自动切换图 LP |
| C9 | 碳捕集约束 | 全部（捕集使能时） | 捕集率、再生气寄生热、热回收（Beiron 65%） |
| C10 | 空间选址 | 全部 | 统一 per-zone siting——不可用技术零容量 |
| C11 | 电平衡 | 全部（CHP/CC 启用时） | CHP 发电 + CC 电耗 + 泵功率 + 电网交换 |
| C12 | 高品位门控 | 全部（TCES 启用时） | TCES 充电仅限 T_max ≥ 150°C |
| C13 | 跨日 SOC | 投资 LP（K=24 全年） | 相邻典型日 SOC 链接 + 周期边界 |
| C14 | 温度梯级 | 全部（高/低温需求注入时） | 高品位（T_max ≥ 90°C）先供高温需求，中/低品位仅供低温需求，余热降级利用（cascade） |
| C15 | 城市场景 | 投资 LP | city_type 限热源组合：北方大城保留 must-run CHP + 分布式占比 ≤30%；北方小城热泵占比 ≥50%；南方全类型 |
| C16 | 温度匹配 | 全部（legacy 管网定义时） | 低温热源接入高温管网按 T_max / T_network 折算出力上界（legacy_temp） |
| C17 | 管网输送 | 全部（剩余容量注入时） | 新热源出力总和 ≤ zone 既有管网剩余输送能力（legacy_network） |
| C18 | 换热站 | 全部（substations 定义时） | 一次侧到达量 ≤ Σ capacity × delta_T_ratio；C18b 热损在 C2 内就地折减 |

附加工厂（无 C 编号，按需激活）：

| 工厂 | 职责 |
|---|---|
| `retrofit` | 灵活性改造——降低最低负荷、扩展容量 |
| `biomass_supply` | 生物质年度总量 + 月度可用性（供应链） |
| `chp_min_load` / `chp_coupling` | CHP 最低稳燃出力 + 电-热凸可行域（O8/O9） |
| `min_uptime` | 最小启停时间软约束（默认关闭，legacy） |
| `carbon_capture_economics` | 捕集成本项（占位，Sprint 5） |
| `piecewise_1d/2d, convex_hull, segmented_pipe, two_node_storage` | 分段线性化工具工厂（由其他工厂间接调用） |

## 技术目录

8 种热源 + 5 种储热：

| 热源 | 品位 | 类型 | 改造 | 捕集 | 关键行为 |
|---|---|---|---|---|---|
| 燃煤 CHP | 高 | 既有基荷 | ✓ | ✓ | 爬坡 3%/h，最低负荷 40% |
| 燃气锅炉 | 高 | 既有调峰 | — | ✓ | 爬坡 50%/h，最低负荷 10% |
| 空气源热泵 | 中 | 新建 | — | — | COP = f(T_ambient)，2D SOS2 |
| 水源热泵 | 中 | 新建 | — | — | COP 稳定，需水源 |
| 光热 | 低 | 新建 | — | — | 仅昼间，冬季低 CF |
| 工业余热 | 低 | 新建 | — | — | 稳定，受工业排班约束 |
| 生物质锅炉 | 中 | 新建 | — | ✓ | 碳中性燃料，高 OPEX |
| 电锅炉 | 低 | 新建 | — | — | η ≈ 0.99，全区间，快速爬坡 |

| 储热 | 类型 | RTE | 自放电 | C-rate | 充热来源 | 中国实证 |
|---|---|---|---|---|---|---|
| 热水罐 (TTES) | 日调节 | 88% | 0.2%/h | 0.3 | 任意热源 | SPIC ~100,000 m³ 累计 |
| 坑储热 (PTES) | 跨季节 | 62–75% | 0.03–0.05%/h | — | 任意热源 | 济南唐冶 81,000 m³ (2024) |
| 钻孔储热 (BTES) | 跨季节 | ~70% | 0.02–0.03%/h | — | 任意热源 | 赤峰 468 孔 (2016, 世界最大 HT-BTES) |
| 含水层储热 (ATES) | 跨季节 | 60–80% | 0.03–0.05%/h | 0.2 | 任意热源 | 上海鲜花港 (2015) |
| 热化学 (TCES) | 跨季节 | 75% | ~0.01%/h | — | 仅高品位热源 (≥150°C) | 浙大/清华中试级 |

## 分段线性化策略

全部非线性经连续 LP 公式处理，无二值变量：

| 非线性 | LP 方法 | 网格 |
|---|---|---|
| 热泵 COP = f(T_ambient, T_supply) | 2D SOS2 双线性 | 3×3 或 5×5 |
| CHP 电-热可行域 | 凸多边形约束 | 4–8 顶点 |
| 管道热损（指数衰减） | 分段管道模型 | 3–5 段 |
| 管道压损（二次） | 1D SOS2 | 3 段 |
| 管道造价（凹函数） | 1D SOS2 三段 | 0–20 / 20–80 / 80+ MW |
| 储热温度分层 | 双节点冷/热模型 | 2 节点 |

## 求解规模

默认配置：|I| = 8-14 热源，|S| = 2-5 储热，|Z| = 4-6 分区，分段线性化 3 段 × ~5 项非线性技术。

| 阶段 | \|T\| | 变量 | 约束 | 类型 | 目标求解 |
|---|---|---|---|---|---|---|
| 投资 LP（无 C13） | 144–288（6–12 典型日 × 24h） | ~40K | ~30K | LP | <10 s |
| 投资 LP（C13, K=24） | 576（24 典型日 × 24h） | ~72K | ~50K | LP | <20 s |
| 运行 LP | 2544–3624（全采暖季） | ~250K | ~200K | LP | 30–120 s |
| MPC LP（48h 窗口） | 48 | ~5K | ~4K | LP | <0.5 s |
| MPC NN 模式 | 48→6 | — | — | TFT + ResMLP + 投影 LP | <10 ms |
| 负荷预测 NN | 72→48 | ~5M | — | TFT 推理（pytorch-forecasting） | <8 ms |
| 策略网络 NN | 80→32 | ~10.6M | — | ResMLP 推理（纯 PyTorch） | <5 ms |

全部特色功能叠加后变量数增量 <5%，投资 LP 在 HiGHS 能力范围内。

## 目录结构

```
contracts/                      # 共享数据契约（纯 Pydantic + 纯函数，零内部依赖）
├── scenario.py                 # ScenarioModel + JSON I/O + BuildingStats（优化层预备）
├── physical.py                 # 物理组件 schema（被 composer 消费）
├── schedule.py                 # 时变需求曲线纯函数（occupancy/DHW/质调节——seed 确定性重建）
├── sim_spec.py                 # BuildingSpec（21 项逐栋热工字段）+ envelope_to_rc（2R1C 参数）
├── model_input.py, mpc.py      # 优化输入/输出契约
├── archetypes.py, boundary.py  # 原型参数、边界条件

thermanexus/                    # 核心库（Python，零 web 依赖，依赖 contracts/）
├── physics/                    # 组件物理（building, heat_source, storage, network, distribution, piecewise, capture_unit）
├── data/                       # 数据管线（weather, demand, demand_source, clustering, pipeline, persistence, calibration, io）
├── analysis/                   # 后处理（economics, emissions, exergy, reuse, route_compare, sensitivity, quality, comfort, decision, capture 等 21 模块）
├── optimization/               # LP 引擎（investment, operation, objectives, solver, pareto, constraints/ C1–C18 + 附加工厂）
├── forge/                      # 离散决策引擎（topology*, siting*, classification, pipe_sizing, diagnostics, hydraulic_checker, spatial_clustering）
├── control/                    # MPC + TFT + ResMLP + ONNX 导出（mpc, projection, forecast, train — NN 训练已实装）
└── visualization/              # matplotlib 静态图（脚本用，非 app 使用）

thermasim/                      # 数值仿真纯库（零 HTTP，仅 contracts/ + NumPy，与 thermanexus/ 零 imports）
├── models/                     # 2R1C 建筑 + 非线性水力（rc_network, hydraulics）
├── simulation/                 # 仿真器（building, engine, network, noise, source, storage）
└── generation/                 # 离线数据生成（demand, pipeline, scenario, weather）

orchestration/                  # 顶级编排层（唯一后端服务 FastAPI :8002，进程内组合 thermanexus + thermasim）
├── api/                        # 薄 HTTP 封装，不含业务逻辑（main, schemas, routes/ 17 组端点）
├── core/                       # 零 HTTP 编排核心（planning, closed_loop, pipeline, assemble, diagnostics）
└── backends/                   # 引擎接入（thermasim SimulatorBackend 等）

composer/                       # 数据管线（contracts/ 含 schedule.py + geopandas + shapely + scikit-learn）
├── pipeline.py                 # 主编排 + building_stats zone 聚合（优化层预备）
├── building_factory.py → gba_reader.py, osm_reader.py   # 6 步生成（Step 6 = 24 项逐栋热工/末端/时段/水力学参数）
├── demography.py, weather_mapper.py, price_deriver.py, zone_partition.py
├── validation.py, gpkg_writer.py, meta_writer.py, matrix_writer.py
├── connector.py, virtual_city.py   # 虚拟城市生成 + 建筑-道路连接
├── cli.py, constants.py, types.py  # CLI 入口与共享常量（constants 含 qf 分类型/kr/末端默认查表）
└── tile.py                     # gpkg → pmtiles（可选）

frontend/                       # Next.js 16 前端（纯展示 + 交互）
├── app/                        # App Router（solve, optimize, dashboard, mpc, city, scenario, plan, prepare, topology, compose, validate, dev-hub）
├── components/                 # charts/（10 组件）, network/, mpc/, llm/, city/, nav/
├── lib/                        # api.ts, city-data.ts, onnx.ts, llm.ts, scenario-tools.ts
└── types/                      # scenario.ts, city.ts（跨栈契约）

docs/                           # 设计规格 + 推导 + 教程
├── design/                     # 架构文档（architecture-overall.md 等）
├── derivations/                # 数学推导（algorithm/ physics/ architecture/ cross-disciplinary/）
├── superpowers/specs/          # 设计规格（29 份）
├── archived/                   # 历史废弃文档（sprint 计划 32 份、INSIGHTS 旧日志、interface-contracts、alternatives、complexity、lean 评估）
├── tutorial/                   # 先修教程（P1–P19，19 份）
├── ip/                         # 知识产权产出计划
└── meetings/                   # 会议纪要

ref/                            # 竞赛资料 + 文献
├── topic/                      # 竞赛发榜文件
├── literature/                 # 文献系统（analysis/: filter, sorted, cross-disciplinary, report-citations, guidelines）
└── survey/cnki-database/       # CNKI 字段清单

data/                           # 数据集
├── composed/city/              # composer 产出（7 城市 gpkg + meta.json）
├── processed/                  # SQLite DB（buildingdata-xauat.db, statistical-data-cnki.db）
├── external/                   # 原始外部数据（gba LoD1, OSM PBF）
└── derived/                    # 运行时输出

scripts/                        # CLI 入口（build-db-*, compose_cmab, peak_design_baseline, stress_test_virtual, zone_count_sweep, technology_screening, depgraph 等）
tests/                          # pytest（≥80% 覆盖率目标）
reports/                        # 报告需求文档
```

## 关键设计决策

1. **纯 LP + 离散决策分离**——optimization/ 采用纯 LP + SOS2（连续变量），forge/ 采用 MILP/启发式/规则处理离散决策（拓扑/选址/分类/管径），两者代码解耦、计算迭代
2. **两阶段分解**——投资 LP 用典型日捕获负荷分布形状，运行 LP 全时序检验可行性，永不合并；C13 跨典型日 SOC 递推支持跨季节储热经济性决策
3. **层次化网络**——一次环/枝网 + 二次枝网，递归聚合-解聚协议；Z>20 可选超图层三层分解
4. **ε-约束 Pareto**——不使用权法和；每点回答"在 ε_k 排放上限下最低成本方案"
5. **双 NN + LP 闭环**——TFT 预测负荷 + ResMLP 调度 + 投影 LP 保证可行性；LP 生成训练数据，NN 加速推理
6. **逐时分辨率**——建筑 τ ~50–200h 主导，亚小时无物理意义
7. **插件架构**——灵活性改造、跨季节储热、碳捕集、建筑产消者由 config 开关激活，约束工厂检查存在性后注入
8. **LLM 协驾**——浏览器端 function calling（12+5 工具 + Zod 校验 + 快照回退），LLM 读写 solver 输出实现优化闭环；API 调用经 FastAPI 后端代理，凭据存于环境变量

## 文档

| 文档 | 位置 |
|---|---|
| 设计规格（29 份） | [docs/superpowers/specs/](docs/superpowers/specs/) |
| Sprint 计划（32 份，已归档） | [docs/archived/plans/](docs/archived/plans/) |
| 推导总目 (TOC) | [docs/derivations/TOC.md](docs/derivations/TOC.md) — 64 份实现 + 10 规划中（另有 physics/_shared/ 支持文档 5 份） |
| 架构文档 | [docs/design/architecture-overall.md](docs/design/architecture-overall.md) |
| 文献筛选 | [ref/literature/analysis/01-filter.md](ref/literature/analysis/01-filter.md) |
| 文献设计洞察 | [ref/literature/analysis/02-sorted.md](ref/literature/analysis/02-sorted.md) |
| 文献阅读顺序 | [ref/literature/analysis/02-sorted.md](ref/literature/analysis/02-sorted.md) |
| 文献报告引用图 | [ref/literature/analysis/05-report-citations.md](ref/literature/analysis/05-report-citations.md) |
| 赛题缺口与洞察 | [INSIGHTS.md](INSIGHTS.md) |
| 教程（P1–P19）| [docs/tutorial/](docs/tutorial/) |

## NN 训练（离线）

```bash
# TFT 负荷预测训练（合成数据，1 epoch 验证）
uv run python -c "from thermanexus.control.forecast import train_tft; train_tft(None, None, 'models/load_forecast.onnx', epochs=1)"

# ResMLP 策略网络训练（合成数据，1 epoch 验证）
uv run python -c "from thermanexus.control.train import train_mpc_policy; train_mpc_policy(None, n_samples=200, output_path='models/mpc_policy.onnx', epochs=1)"

# 全量训练（通过 SLURM 提交，使用 data/config/training.yaml 中的超参）
# sbatch scripts/train_tft.sh / sbatch scripts/train_resmlp.sh
```

超参配置：`data/config/training.yaml`（TFT + ResMLP + TCN/XGBoost 基线分段管理）

### 多算法负荷预测 Benchmark（比赛实验）

当前仓库同时提供 **Persistence / Seasonal Naive / XGBoost / TCN / TFT / XGB+TCN Ensemble**。
所有模型统一为 **72h 历史 → 48h P10/P50/P90**，并使用同一套 MAE、RMSE、CVRMSE、NMBE、sMAPE、峰值误差、区间覆盖率和 Pinball Loss 指标。

```bash
# XGBoost 与绘图依赖
uv sync --extra ml

# 快速冒烟实验（使用仓库 TRNSYS 北京办公建筑逐时数据）
uv run python scripts/benchmark_forecasters.py \
  --models persistence,seasonal,xgboost,tcn \
  --tcn-epochs 3 --xgb-estimators 20

# 完整模型对比（TFT 建议 GPU）
uv run python scripts/benchmark_forecasters.py \
  --models persistence,seasonal,xgboost,tcn,tft \
  --tcn-epochs 100 --tft-epochs 50 --xgb-estimators 250
```

结果写入 `artifacts/forecast_benchmark/`：
- `forecast_benchmark.csv/json`：统一测试集指标；
- `plots/`：48h 预测曲线与 P10-P90 区间；
- `benchmark_run_metadata.json`：数据切分、天气模式、训练指标、ensemble 权重。

> 注意：TRNSYS fixture 只有**实测**室外温度，没有 NWP 预报，因此默认 `weather_mode=oracle`，用于公平比较负荷模型架构。正式比赛报告应替换为发榜方提供的未来天气预测数据，避免把 oracle weather 结果表述为真实部署精度。

## 快速开始

```bash
# Python 环境
uv sync
uv sync --group dev

# 运行全部测试
uv run pytest -v --cov=thermanexus

# 启动后端（orchestration :8002——唯一后端服务）
uv run uvicorn orchestration.api.main:app --reload

# 启动前端
cd frontend && npm install && npm run dev
```

## 团队

10 人（能源 7 + 数学 3），三条并行开发线。Git Conventional Commits，PR 审核制。

## 时间线

- **Sprint 2**: 核心扩展（分段线性化接入 + 二级树）
- **Sprint 3**: 端到端闭环
- **Sprint 4**: 智能层（NN 训练 ✅ + MPC + 三特色）— TFT/ResMLP 训练实装完成，ONNX 导出 + 推理链路端到端验证通过
- **Sprint 5**: 多场景 + 打磨 + LLM 编辑器
- **Sprint 6**: 文档 + 固化
- **9/15** 提交截止
