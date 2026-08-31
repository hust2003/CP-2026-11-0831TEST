# 部署、测试与工程管理

> 拆分自 [architecture-overall.md](../architecture-overall.md)
## 11. 部署架构

### 11.1 Docker Compose 拓扑

```yaml
# docker-compose.yml
services:
  backend:
    build: .
    ports: ["8002:8002"]
    environment:
      - HIGHS_PATH=/usr/local/bin/highs
      - ONNX_MODEL_DIR=/app/models
      - LLM_API_KEY=${LLM_API_KEY}      # optional
      - LLM_BASE_URL=${LLM_BASE_URL}    # optional
    volumes:
      - ./config:/app/config:ro          # scenario JSON (read-only)
      - ./models:/app/models:ro          # ONNX models
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8002/health"]

  frontend:
    build: ./frontend
    ports: ["3000:3000"]
    environment:
      - NEXT_PUBLIC_API_URL=http://backend:8002
    depends_on:
      backend:
        condition: service_healthy
```

单容器 FastAPI + HiGHS + ONNX Runtime——浏览器访问 `localhost:3000`。

### 11.2 环境变量与密钥管理

| 变量 | 位置 | 用途 | 默认值 |
|------|------|------|--------|
| `HIGHS_PATH` | backend env | HiGHS 可执行文件路径 | `highs` (PATH) |
| `ONNX_MODEL_DIR` | backend env | ONNX 模型目录 | `./models` |
| `LLM_API_KEY` | docker-compose env | LLM API 密钥 (optional, orchestration 服务读取) | — |
| `LLM_API_BASE` | docker-compose env | LLM API base URL (orchestration 服务读取) | — |
| `NEXT_PUBLIC_API_URL` | frontend build arg | 后端地址（orchestration 唯一后端） | `http://localhost:8002` |

无密钥写入代码或版本控制——全部通过 Docker Compose 环境变量注入。

---


## 12. 测试策略

### 12.1 测试层级

| 层 | 框架 | 覆盖目标 | 当前状态 |
|----|------|---------|---------|
| Python 单元测试 | pytest + pytest-cov | ≥80% / 模块 | 128 tests, 100% cov |
| Python 契约测试 | pytest | 每 physics/optimization 模块 ≥2 tests | 持续扩展 |
| TypeScript 类型检查 | `tsc --noEmit` | 零错误 | 通过 (仅预存 onnxruntime-web 缺失) |
| 前端组件测试 | Vitest / Jest + Testing Library | 每组件 render 不崩溃 | 待建立 |
| API 集成测试 | pytest + httpx | 每端点 200 / 404 / 超时 | 待建立 |
| E2E 测试 | Playwright | 场景上传 → 优化 → dashboard → MPC | Sprint 3 |

### 12.2 契约测试规范

契约测试不依赖 Pyomo solve——仅验证：(a) 约束添加到 model 后 hasattr 可检测; (b) 固定变量值后约束表达式 `pyo.value()` 返回正确布尔值; (c) 已知 infeasible 赋值被检测。参见 `tests/test_piecewise.py` 的 28 个测试为模板。

### 12.3 CI 管线

```bash
# Python
uv run ruff check thermanexus/ thermasim/ contracts/ composer/ orchestration/   # Lint
uv run mypy --strict thermanexus/ thermasim/ contracts/ composer/ orchestration/  # Type check
uv run pytest --cov=thermanexus --cov-fail-under=80  # Tests

# TypeScript
cd frontend && npx tsc --noEmit                # Type check
cd frontend && npx vitest run                  # Tests (待建立)

# 仅当全部通过后才允许 merge
```

---


## 13. 开发路线图

### 13.1 Sprint 规划

| Sprint | 日期 | Gate | 关键交付 |
|--------|------|------|---------|
| Sprint 1 ✅ | 2026-06-11 – 06-21 | 上下文分层就绪 + 代码基线清零 | CLAUDE.md 12 层; config/models.py; 3 预设 JSON 校验通过; 45→128 tests |
| Sprint 2 | 06-22 – 07-05 | `run_all.py` 产出正确优化输出 | physics/ 7 模块; optimization/ constraints.py + solver.py + investment.py + operation.py; data/ 全部; api/ CRUD + /optimize; frontend/ scenario + optimize 页面; **TOU 逐时电价 (`EconomicParams.electricity_price_profile`); 峰值负荷独立约束; COP comparison 脚本提前** |
| Sprint 3 | 07-06 – 07-19 | 浏览器 → API → LP → 图表全闭环 | pareto + MPC LP mode; 9 图表组件; dashboard + MPC 页面; E2E 测试; **forge/ 骨架 + k-medoids 迁移 + pipe_sizing 离散枚举 + 热力站 MST; 管段传输延迟; 热源启停软约束; 泵功耗电平衡; dispatch_variation_penalty; HeatSource 环境温度修正; 1R1C 朝向分解; data/calibration.py; 储热容量上限字段** |
| Sprint 4 | 07-20 – 08-02 | NN 推理 <10ms/step; 舒适约束保持 | TFT 训练 + ResMLP 训练 + ONNX 导出; MPC NN mode; 特征模块 (retrofit, capture, TCES); **forge/topology Delaunay+GIS 候选生成 + forge/classification 规则引擎 + forge/siting 储热站 GIS; 水力收敛可视化; 管段热惰性方案 B; analysis/exergy.py; analysis/comfort_quality.py; LLM 优化智能体读工具扩展; GISMapView.tsx; HI 热力图 + 密度热力图 + 管段 tooltip** |
| Sprint 5 | 08-03 – 08-16 | 3 场景正确; 覆盖率 ≥80% | 多场景端到端; 跨学科模块; MILP-LP 紧性; sensitivity; LLM 协驾; frontend polish; **forge/topology Steiner MILP + forge/siting 热源站 MILP + forge/clustering OPTICS + forge/diagnostics 全部; 关键 zone 冗余供热; CC/TCES 耦合分解 + 诊断; analysis/capture.py + analysis/exergy_storage.py; 决策解释层; 传统方法 baseline; 聚合误差审计; OPTICS 自动分区; Leiden 复合边权重; 热启动 MLP; 自适应分段** |
| Sprint 6 | 08-17 – 09-14 | 5 项交付物提交 | 报告 (≤10K words); PPT; 数据交付物; 硬ening; 彩排; **供热安全韧性报告子节（report-strategy.md §7.6）** |

### 13.2 团队分工

| 分组 | 人数 | Sprint 2–3 | Sprint 4 | Sprint 5 | Sprint 6 |
|------|------|-----------|---------|---------|---------|
| Energy (physics + optimization + forge) | 4 | constraints.py + physics/ + optimization/ + forge 骨架 + pipe_sizing + MST | TFT/ResMLP 训练 + MPC LP mode + forge/topology Delaunay+GIS + forge/classification + forge/siting GIS | 3 场景 + cross-disciplinary 模块 + forge Steiner MILP + forge/siting MILP | 报告 §3–§7 |
| Math (data + analysis + validation) | 3 | data/ 全部 + demand_source.py | ONNX 导出 + 推理链 | validation 4 脚本 + cross-disciplinary 5 模块 + forge/clustering OPTICS + forge/diagnostics 全部 | 报告 §8–§9 + 数据交付 |
| Frontend | 2 | scenario/optimize 页面 | 9 图表 + dashboard + MPC 页面 | LLM 协驾 + NetworkEditor + polish | PPT + 彩排 |
| API | 1 | CRUD + /optimize | /pareto + /mpc + 错误处理 | ONNX 模型加载 | 硬ening + 部署验证 |

### 13.3 实现清单汇总（含 PLANNED 补充）

以下汇总所有模块的实现量估算，覆盖 CLAUDE.md、architecture-overall.md 和 PLANNED.md（v2.0 §6–§7 + §9）全部已规划的模块。

#### Python 模块

| 包 | 模块 | 行数 | Sprint | 出处 |
|----|------|------|--------|------|
| `physics/` | `distribution.py` — MST 热力站选址 + 距离函数 | ~120 | 3 | PLANNED §1.1 |
| `physics/` | `network.py` — 管段传输延迟 + 热惰性方案 B | ~60 | 3–4 | PLANNED §1.2, §8.1.7 |
| `physics/` | `building.py` — 1R1C 朝向分解 | ~30 | 3 | PLANNED §8.1.6 |
| `physics/` | `heat_source.py` — `max_load(T_ambient)` 环境修正 | ~5 | 3 | PLANNED §8.1.2 |
| `data/` | `calibration.py` — 建筑参数最小二乘标定 | ~60 | 3 | PLANNED §8.1.5 |
| `data/` | `weather.py` — 平面辐照度计算（朝向分解依赖） | ~40 | 3 | PLANNED §8.1.6 |
| `data/` | `clustering.py` — OPTICS 自动分区 + 密度系数 | ~230 | 5 | PLANNED §2.1, §2.3 |
| `optimization/` | `constraints.py` — 峰值负荷约束 + 启停软约束 + 泵电平衡 | ~55 | 2–4 | PLANNED §4 #1/#3, §1.3 |
| `optimization/` | `objectives.py` — `dispatch_variation_penalty` | ~20 | 3 | PLANNED §8.1.1 |
| `optimization/` | `solver.py` — `solve_with_hydraulic_feedback()` | ~60 | 4 | PLANNED §8.2.2 |
| `optimization/` | `warmstart.py` — 热启动 MLP | ~300 | 5 | CLAUDE.md §9.2 |
| `optimization/` | `coupling.py` — 块坐标下降框架 | ~80 | 5–6 | PLANNED §8.2.5 |
| `optimization/` | `capture_subproblem.py` — CC 子 LP | ~60 | 5–6 | PLANNED §8.2.5 |
| `optimization/` | `tces_subproblem.py` — TCES 子 LP | ~60 | 5–6 | PLANNED §8.2.5 |
| `optimization/` | `adaptive_piecewise.py` | ~50 | 5 | §4.10 |
| `optimization/` | `hypergraph.py` | ~200 | 5 | §4.10 |
| `forge/` | `topology.py` — Delaunay+GIS + Steiner MILP + 冗余约束 | ~250 | 4–5 | §4.4.1, PLANNED §8.2.3 |
| `forge/` | `siting.py` — 热源站 MILP + 热力站 MST + 储热站 GIS | ~180 | 4–5 | §4.4.2 |
| `forge/` | `clustering.py` — k-medoids + OPTICS + 密度系数 | ~260 | 3–5 | §4.4.3 |
| `forge/` | `classification.py` — 多范式规则引擎 | ~80 | 4 | §4.4.4 |
| `forge/` | `pipe_sizing.py` — 离散管径枚举 | ~120 | 3 | §4.4.5 |
| `forge/` | `diagnostics.py` — HI + 聚合审计 + Leiden | ~210 | 5 | §4.4.6 |
| `analysis/` | `exergy.py` — 㶲效率分解 | ~100 | 4 | PLANNED §8.1.4 |
| `analysis/` | `comfort_quality.py` — 舒适度指标 | ~30 | 4 | PLANNED §1.4 |
| `analysis/` | `explain.py` — 决策解释层 | ~100 | 5 | PLANNED §1.6 |
| `analysis/` | `capture.py` — CC 分析 | ~120 | 5 | PLANNED §8.2.6 |
| `analysis/` | `exergy_storage.py` — TCES 分析 | ~120 | 5 | PLANNED §8.2.6 |
| `analysis/` | `coupling_diagnostics.py` — 耦合诊断 | ~70 | 5–6 | PLANNED §8.2.5 |
| `analysis/` | `metrics.py` — 聚合审计 + HI + Leiden（已迁 forge/） | ~180 | 5 | §4.10 |
| `analysis/` | `storage_bound.py` | ~150 | 5 | §4.10 |
| `analysis/` | `economics.py` — LMP 分解 | ~50 | 5 | §4.10 |
| `analysis/` | `sensitivity.py` | ~20 | 5 | PLANNED §4 #5 |
| `scripts/` | `cop_comparison.py` | ~100 | 2–3 | PLANNED §8.1.8 |
| `scripts/` | `peak_design_baseline.py` | ~50 | 5 | PLANNED §1.5 |
| `scripts/` | `empirical_gap.py` | ~200 | 5 | §4.10 |
| `scripts/` | `admm_self_check.py` | ~100 | 5 | §4.10 |
| `config/` | `models.py` — TOU 电价 + 朝向字段 + 储热容量 + 管段新字段 | ~40 | 2–3 | PLANNED §8.1.3, §8.1.6, §5.1 |

#### TypeScript 模块

| 组件/文件 | 功能 | 行数 | Sprint | 出处 |
|-----------|------|------|--------|------|
| `GISMapView.tsx` | MapLibre GL JS GIS 地图叠加层 | ~250 | 4 | PLANNED §8.2.4 |
| `NetworkEditor.tsx` 扩展 | 水力约束违规红色脉冲 + 收敛绿色动画 | ~120 | 4 | PLANNED §8.2.2 |
| `scenario-tools.ts` 扩展 | 5 个优化结果读工具 | ~200 | 4 | PLANNED §8.2.1 |
| 候选根节点排名面板 | Top 3 展示 + 手动切换 + 对比触发 | ~80 | 4 | PLANNED §7 |
| GIS 叠图标记 | 推荐根节点地图标记 + 候选着色 | ~50 | 4 | PLANNED §7 |
| 自动分区建议界面 | OPTICS 结果渲染 + 手动调整 + 确认 | ~100 | 5 | PLANNED §7 |
| HI 热力图 + 密度热力图 | 对角/非对角 HI + GIS 叠图 | ~100 | 4 | PLANNED §7 |
| 管段 tooltip | hover 显示 HI 变化 + 负荷规模增量 | ~30 | 5 | PLANNED §7 |

---


## 14. 风险分析

| 风险 | 概率 | 影响 | 缓解措施 |
|------|------|------|---------|
| CABR 提供的建筑/管网数据不充分 | 中 | 高——无法生成合理需求/拓扑 | `BuildingArchetype` 目录生成合理默认值; `DemandSource` 抽象容纳历史数据; 合成数据管道自包含 |
| 分段线性化破坏 LP 收敛 | 低 | 中——运行 LP infeasible | 逐模块增量接线 + per-module 测试; fallback 旧线性模型 |
| TFT / ResMLP 训练不收敛 | 中 | 低——NN 仅加速, LP 始终可用 | LP mode MPC 是始终可用的 fallback |
| HiGHS 大规模 LP 性能不达预期 | 低 | 中——投资/运行 LP 超时 | 热启动 MLP 加速; 降低典型日数; 减少分段 |
| Next.js 开发复杂度被低估 | 中 | 中——前端延期 | Sprint 2 锁定组件接口; Sprint 3 E2E demo 先于美化 |
| 团队协调开销（3 并行流 10 人） | 中 | 中——接口断裂 | Sprint 1 锁定 API 契约 + TS 类型; 周度跨流同步; PR-based 集成 |
| 其他队伍的数据驱动方法在"计算效率"上得分更高 | 低 | 低——加权和 | 热启动 MLP 缩短 30–120s 差距; `benchmarks.py` 量化 LP 在可行性上的优势 |
| 南方场景缺少真实管段/坐标数据 | 中 | 低——零代码变更 | 合成坐标 + OSM 道路网络运行同一管线 |

---


## 15. 附录

### 附录 A — 技术目录参数表

完整参数见 `config/techno_economic.json`。关键默认值摘要：

| 技术 | capex | opex_fixed | opex_variable | 寿命 | 效率/COP | 爬坡率 |
|------|-------|-----------|--------------|------|---------|--------|
| coal_chp | 6,000 CNY/kW | 200 CNY/kW·y | 50 CNY/MWh | 30 y | 0.85 | 3%/h |
| gas_boiler | 800 CNY/kW | 30 CNY/kW·y | 20 CNY/MWh | 20 y | 0.92 | 50%/h |
| air_source_hp | 3,500 CNY/kW | 60 CNY/kW·y | 0 | 20 y | f(T_amb) | 20%/h |
| water_source_hp | 4,000 CNY/kW | 70 CNY/kW·y | 0 | 25 y | 4.0 | 20%/h |
| solar_thermal | 2,500 CNY/kW | 40 CNY/kW·y | 0 | 25 y | — | — |
| biomass_boiler | 2,200 CNY/kW | 100 CNY/kW·y | 80 CNY/MWh | 20 y | 0.85 | 15%/h |
| electric_boiler | 600 CNY/kW | 15 CNY/kW·y | 0 | 20 y | 0.99 | 100%/h |
| waste_heat | 1,000 CNY/kW | 25 CNY/kW·y | 0 | 25 y | — | — |
| water_tank (TTES) | 200 CNY/kWh | 5 CNY/kWh·y | — | 25 y | 88% RTE | — |
| pit_storage (PTES) | 150 CNY/kWh | 3 CNY/kWh·y | — | 30 y | 62–75% RTE | — |
| borehole (BTES) | 250 CNY/kWh | 4 CNY/kWh·y | — | 40 y | ~70% RTE | — |
| aquifer (ATES) | 180 CNY/kWh | 4 CNY/kWh·y | — | 30 y | 60–80% RTE | — |
| thermochemical | 500 CNY/kWh | 8 CNY/kWh·y | — | 25 y | 75% RTE | — |

### 附录 B — 文件索引

| 文件 | 行数 | 章节引用 |
|------|------|---------|
| `CLAUDE.md` | ~350 | 全局 |
| `thermanexus/config/models.py` | 780 | §4.2 |
| `thermanexus/config/model_input.py` | ~90 | §4.2 |
| `thermanexus/physics/piecewise.py` | 279 | §4.3.2 |
| `thermanexus/physics/building.py` | 383 | §4.3.1 |
| `thermanexus/analysis/decision.py` | 91 | §4.8 |
| `frontend/types/scenario.ts` | 189 | §6.3 |
| `frontend/lib/api.ts` | 60 | §6.1 |
| `frontend/lib/onnx.ts` | 58 | §9.3 |
| `tests/test_config.py` | 41 tests | §12 |
| `tests/test_building.py` | 36 tests | §12 |
| `tests/test_piecewise.py` | 28 tests | §12 |
| `tests/test_decision.py` | 9 tests | §12 |
| `tests/test_cabr_platform.py` | 14 tests | §12 |
| `config/default.json` | 287 | §3.4 |
| `config/small_city_clean.json` | — | §3.4 |
| `config/southern_new_build.json` | — | §3.4 |
| `config/techno_economic.json` | — | §3.4.3, 附录 A |
| `docs/archived/interface-contracts.md` | ~650 | §4 各子节 |
| `docs/derivations/algorithm/` (14 文件) | — | §7.1, §7.2, §7.4, §7.12 |
| `docs/derivations/physics/` (22 文件) | — | §4.3 |
| `thermanexus/forge/` (6 模块 + `__init__.py`) | ~1,100 (规划) | §4.4 |
| `thermanexus/optimization/hypergraph.py` | ~200 | §3.1.6, §4.5.3, §7.4 |
| `thermanexus/optimization/coupling.py` | ~80 | §4.5.3 |
| `thermanexus/optimization/capture_subproblem.py` | ~60 | §4.5.3 |
| `thermanexus/optimization/tces_subproblem.py` | ~60 | §4.5.3 |
| `thermanexus/analysis/exergy.py` | ~100 | §4.8 |
| `thermanexus/analysis/comfort_quality.py` | ~30 | §4.8 |
| `thermanexus/analysis/explain.py` | ~100 | §4.8 |
| `thermanexus/analysis/capture.py` | ~120 | §4.8 |
| `thermanexus/analysis/exergy_storage.py` | ~120 | §4.8 |
| `thermanexus/analysis/coupling_diagnostics.py` | ~70 | §4.8 |
| `thermanexus/data/calibration.py` | ~60 | §4.6 |
| `frontend/components/network/GISMapView.tsx` | ~250 | §6.1, §7.10 |
| `PLANNED.md` | — | §13.3（实现清单来源，合并后转为状态追踪） |
| `docs/design/report-strategy.md` | — | §7.6（供热韧性 §7.6） |
| `docs/superpowers/specs/2026-06-11-thermanexus-design.md` | — | §13 |
| `docs/archived/plans/2026-06-12-sprint-2-6-overview.md` | — | §13 |

### 附录 C — 术语表

| 术语 | 缩写 | 定义 |
|------|------|------|
| 一次管网 | Primary Network | 连接 heat source site 与 zone substation 的输送管网（图拓扑, ~6 节点） |
| 二次管网 | Secondary Network / Distribution Tree | zone 内从热力站到建筑集群的分配管网（树拓扑） |
| 建筑集群 | Building Cluster | 同原型、同 zone 的建筑聚合——最小空间建模单元 |
| 典型日 | Typical Day | k-medoids 聚类中心日——用于投资 LP 缩减时序 |
| 分段线性化 | Piecewise Linearization (PWL) | 用分段线性函数逼近非线性关系——替代二进制变量 |
| SOS2 | Special Ordered Set of type 2 | 最多两个连续权重非零的凸组合——HiGHS 原生支持 |
| 投资 LP | Investment LP | 容量规划 LP——决策各技术各 zone 的新增 MW |
| 运行 LP | Operation LP | 全采暖季调度验证 LP——固定容量, 验证运营可行性 |
| MPC | Model Predictive Control | 滚动时域控制——48h lookahead, 1h 步长 |
| ε-约束 | ε-constraint | 将排放作为约束、最小化成本的多目标方法 |
| 供热曲线 | Heating Curve | 室外温度与所需供水温度的对应关系 |
| TOU | Time-of-Use | 分时电价 (尖峰/高峰/平段/低谷) |
| TTES | Tank Thermal Energy Storage | 水罐储热（日调节） |
| PTES | Pit Thermal Energy Storage | 坑式储热（跨季节, 默认选择） |
| BTES | Borehole Thermal Energy Storage | 钻孔储热（跨季节, GIS 门控） |
| ATES | Aquifer Thermal Energy Storage | 含水层储热（跨季节, GIS 门控） |
| TCES | Thermochemical Energy Storage | 热化学储热（高品位充电门控, 未来技术） |
| TFT | Temporal Fusion Transformer | 时序融合 Transformer——72h→48h 负荷预测 |
| ResMLP | Residual Multi-Layer Perceptron | 残差 MLP——状态→调度映射 |
| LCOH | Levelized Cost of Heat | 平准化供热成本 [CNY/MWh] |
| LMP | Locational Marginal Price | 节点边际价格——边际能量 + 拥堵 + 损耗三分量 |
| 㶲 | Exergy | 可用能——能量中可转化为有用功的部分 |
| 4GDH | 4th Generation District Heating | 第四代区域供热——低温 (≤70°C) 双向 |
| Forge | forge/ | 离散决策引擎——与 optimization/ 同级，负责管网拓扑生成、站址优化、时空聚类、范式分类、管径选型、诊断验证。输出场景 JSON |
| 离散决策引擎 | Discrete Decision Engine | Forge 的定位——使用 MILP / 启发式 / 规则 / GIS 处理城市供热规划中的离散决策（二元/组合/分类/枚举），与 optimization/ 的连续 LP 互补 |
| 场景生成引擎 | Scenario Generation Engine | Forge 的答辩定位——从城市空间数据自动生成场景 JSON |
| Steiner 树 | Steiner Tree | 在给定图中寻找连通指定终端节点的最小代价子树——forge/topology.py 用于从候选管段集中选择最优管网拓扑 |
| 超图 | Hypergraph | 超大城市供热分区聚合图——Z > 20 时 Graph 层之上的可选第三分解层。超节点为超区，超边为跨超区骨干管段 |
| 超区 | Super-zone | 若干空间相邻、负荷相似（Pearson r ≥ 0.7）的供热分区的聚合——超图节点 |
| 递归聚合 | Recursive Aggregation | 自底向上的空间分解策略：Tree（建筑集群）→ Graph（区）→ Hypergraph（超区）→ 全系统 |

### 附录 D — 文献体系

文献经过系统筛选、标注和 RIS 导出。管线：

```
search (Scopus/超星/Crossref) → retrieval/ (原始)
  → analysis/01-filter.md (3-tier 筛选: 🟢 Must-Reference 25 + 🟡 Worth-Reference 33 + 🔴 Skip 10)
  → analysis/02-sorted.md (8 阶段阅读顺序 + 设计洞察)
  → analysis/04-cross-disciplinary.md (9 领域跨学科侦察, 103 papers)
  → analysis/05-report-citations.md (报告引用清单, 90 citations)
  → ris-retrieval/ (RIS + CN 标注: N1-标题/N1-摘要/N1-备注 + L1 全文链接)
  + fulltext/ (Elsevier MD + CN 译文, 17 papers)
```

**文献驱动的关键设计洞察**：
- Beiron 2023: 碳捕集再生热 65% 可回热至一次网 → `heat_recovery_fraction` 参数 (§4.3.7)
- Verhelst 2012: 恒定 COP 导致 7–16% 额外运行成本 → SOS2 分段线性化定量辩护 (§7.1)
- Ni 2024: P90 分位数用于舒适约束, P50 用于成本报告 → MPC 分位数感知调度 (§4.7.1)
- Wirtz 2023: LMP 三分量分解 (Schweppe 1988 框架) → `decompose_marginal_price()` (§4.10)
- Marquant 2017: OPTICS 自动聚类 → 可选替代手动 zone 分区 (§4.10)
- Liu 2023: 热力-水力解耦误差 ≤5% → `hydraulic_feasibility()` 后验校核 (§7.10)

---

*ThermaNexus 软件架构文档 · 版本 1.3 · 2026-06-19 · 全文 15 章 + 4 附录 · 同步 spec v1.1–1.3*
