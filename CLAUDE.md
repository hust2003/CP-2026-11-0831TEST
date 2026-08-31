# CLAUDE.md

This file guides Claude Code when working in this repository.

## Project Identity

- **ThermaNexus**: 基于分层递阶优化的城镇供热源网荷储自适应规划寻优平台
- **Competition**: Challenge Cup 2026 "揭榜挂帅", issued by CABR (环能科技) — low-carbon retrofit of large centralized heating
- **Team**: 10 members (能源 7 + 数学 3) · **Deadline**: Sep 15, 2026
- **Tech lead**: Next.js experienced, Python proficient

## Architecture

Full architecture diagram and tech stack: [README.md](README.md). Dependency rules (authoritative here):
- `thermanexus/` depends only on Pyomo + Pydantic + HiGHS + PyTorch + Other 3rd-party Libs — no web deps
- `thermasim/` depends only on Pydantic + NumPy + Other 3rd-party Libs — zero thermanexus imports；纯库（零 HTTP），由 orchestration 进程内驱动
- `composer/` depends only on contracts/ (physical.py + schedule.py) + geopandas + shapely + scikit-learn — zero thermanexus/thermasim imports
- `contracts/` depends only on Pydantic + Other 3rd-party Libs — zero internal deps; consumed by thermanexus, thermasim, and composer
- `orchestration/` depends on `thermanexus/` + `thermasim/` + `contracts/` — 唯一后端服务 :8002；core/ 零 HTTP，组合发生在进程内
- `orchestration/api/` depends on `orchestration/` + `thermanexus/` + `thermasim/` — thin HTTP wrapper, no business logic
- `frontend/` depends only on the single backend (orchestration :8002) via HTTP — never imports `thermanexus/` or `thermasim/` directly
- thermanexus 与 thermasim 互不 import，由 orchestration 进程内组合（零 HTTP，共享 `contracts/` 类型）
- All business computation (LP, ONNX inference) runs server-side; browser rendering (MapLibre GL JS for all business maps; deck.gl only in the standalone /deck-showcase page — deck.gl 9 shaders silently fail on all browsers in this project)

### Python package dependency graph

```
contracts/       ← zero internal deps (Pydantic only, shared by all platforms)
  ↓
thermanexus/     ← imports contracts/
  ├── config/    ← re-exports from contracts.scenario
  ├── physics/   ← depends only on config/
  ├── data/      ← depends on physics/ + config/
  ├── forge/     ← depends on config/ + physics/ + data/ (no import from optimization/)
  ├── optimization/ ← depends on config/ + physics/ (no import from data/ or forge/)
  ├── control/   ← depends on optimization/ + physics/
  ├── analysis/  ← depends on config/ (pure post-processing)
  └── visualization/ ← depends on analysis/ (matplotlib only, NOT used by app)

composer/        ← imports contracts/ (physical.py + schedule.py); zero imports from thermanexus/ or thermasim/
  ├── pipeline.py    (主编排)
  ├── building_factory.py → gba_reader.py, osm_reader.py
  ├── demography.py, weather_mapper.py, price_deriver.py
  ├── validation.py, gpkg_writer.py, meta_writer.py
  └── tile.py (gpkg → pmtiles, 可选)

thermasim/       ← imports contracts/; zero imports from thermanexus/（纯库，零 HTTP）
  ├── models/    ← 2R1C, non-linear hydraulics (independent from thermanexus physics/)
  ├── simulation/ ← building, engine, network, noise, source, storage
  └── generation/ ← demand, pipeline, scenario, weather (offline data generation)

orchestration/   ← 顶级编排层——唯一后端服务 :8002；import thermanexus + thermasim +
  │                contracts（进程内组合，core 零 HTTP）
  ├── core/      ← 零 HTTP：planning 流程、pipeline 阶段、持久化、资源队列、
  │                workflow DSL、装配、闭环、诊断
  ├── backends/  ← SimulatorBackend 实现（in-process 驱动 thermasim 引擎）
  ├── api/       ← 薄 HTTP 壳（main.py + routes/* + schemas.py；端点表见
  │                orchestration/CLAUDE.md）
  └── experiments/ ← 实验模块（16 个：P0–P2 + P1-5 + 工具），
                     python -m orchestration.experiments <name>
```

**Hard rules**:
1. No `thermanexus` module may import from `thermasim/` or `frontend/`
2. No `thermasim` module may import from `thermanexus/`
3. No sibling-package import without explicit justification
4. `physics/` must not import from `optimization/` — physical models don't depend on LP formulations
5. `analysis/` modules are pure functions: data in, numbers out — no Pyomo model references
6. Each `__init__.py` exports exactly the public API; internal helpers prefixed `_`
7. `contracts/` is pure Pydantic — zero imports from any other project package
8. No `thermanexus/` or `thermasim/` module may import `orchestration/` — 组合只发生在 orchestration 内部

### TypeScript: component composition, not inheritance

```
types/scenario.ts     ← zero deps (pure interface definitions)
types/city.ts         ← zero deps (city map module types)
  ↓
lib/api.ts            ← depends on types/scenario.ts
lib/city-data.ts      ← depends on types/city.ts (static data access)
  ↓
components/charts/*   ← props in, JSX out, no side effects
components/network/*  ← isolated from charts
components/city/*     ← MapLibre GL JS 3D city visualization（maplibre 原生渲染，零 deck.gl）
components/mpc/*      ← depends on lib/api.ts
components/nav/*      ← navigation tabs
components/llm/*      ← LLM chat interface
  ↓
pages/*               ← compose components, manage page-level state
```

**Hard rules**:
1. Components prefer pure `(props) => JSX`; side effects (data fetching, map init) via `useEffect` + lib/ functions
2. No component imports another component's internal state or hooks; shared hooks go in `lib/`
3. `lib/api.ts` is the single entry point for all backend API communication — no component calls `fetch()` directly for API endpoints; static data access via `lib/city-data.ts`
4. `NetworkEditor` and `FlowAnimation` communicate only through shared page state, never directly

### Cross-stack contract

TypeScript types in `frontend/types/scenario.ts` are the optimization contract — manually kept in sync with `orchestration/api/schemas.py` and `contracts/scenario.py`. `frontend/types/city.ts` is the city-map contract — kept in sync with `contracts/physical.py` and composer's gpkg/meta.json schema. A Pydantic model change must be reflected in TypeScript types before the corresponding API endpoint is updated.

## Tech Stack

| Layer | Technology |
|---|---|
| Package mgmt | uv (pyproject.toml), npm (frontend), Python 3.14 |
| Data pipeline | Composer: geopandas, pyogrio, shapely, scikit-learn, tippecanoe, pmtiles |
| Core optimization | Pyomo + HiGHS (pure LP, no MILP) |
| Neural MPC | PyTorch → ONNX; TFT (~5M) + ResMLP (~10.6M); pytorch-forecasting + 纯 PyTorch 训练 |
| MPC inference | ONNX Runtime Python (NN <15ms, LP fallback <0.5s) |
| Backend | FastAPI (orchestration:8002 — 唯一后端服务) |
| Frontend | Next.js 16 App Router, Recharts, Cytoscape.js, MapLibre GL JS（业务地图 maplibre 原生；deck.gl 仅 /deck-showcase） |
| Scenario data | JSON, single-file self-contained |
| Statistical data | SQLite (`data/processed/*.db`, Git LFS); raw CSVs in `data/raw/` |
| City map data | GeoPackage + PMTiles (composer output → frontend static files) |
| Lint & type | ruff + mypy `--strict` + `tsc --noEmit` |
| API docs | pdoc (auto-generated from NumPy docstrings → `docs/api/`) |
| Testing | pytest `--cov-fail-under=80` |

## Data Sources & Storage

External data enters ThermaNexus only through composer (see [DECISIONS.md](DECISIONS.md) D- composer-as-single-injection-point). Two SQLite databases back composer lookups; both are reproducible from their raw inputs via builder scripts and are tracked with Git LFS.

| DB | Source | Content | Builder | Raw |
|---|---|---|---|---|
| `data/processed/buildingdata-xauat.db` (~17 MB) | 西建大 [buildingdata.xauat.edu.cn](https://buildingdata.xauat.edu.cn/) | 1045 站气象/气候区/典型年 (stations + missing_endpoints) | `scripts/build-db-xauat.py` | `data/raw/buildingdata-xauat/` |
| `data/processed/statistical-data-cnki.db` (~10 MB) | CNKI 国家统计局 szjk.cnki.net | 105 年度指标 / 378 地域 / 175101 行 (databases + indicators + regions + obs_values + v_values / v_coverage 视图) | `scripts/build-db-cnki.py` | `data/raw/statistical-data-cnki/` |

- **Schema, queries,口径说明**: 见 `data/processed/README.md`（两库合一文档）。
- **字段选用 / 优先级 (P0–R)**: 见 `ref/survey/cnki-database/COMPOSER-FIELDS-TO-USE.md`。
- **Rebuild**: `uv run python scripts/build-db-xauat.py` / `uv run python scripts/build-db-cnki.py`; 校验模式加 `--verify`。
- **不要绕过 composer 直接查询任何 .db**——数据流单向注入是架构硬约束。
- CNKI 指标含三套城区/市区/市辖区口径，composer 映射时只能采其一（默认全市口径，详见选用表）。

## Key Design Decisions

Core decisions in [DECISIONS.md](DECISIONS.md). TL;DR: pure LP + SOS2 (no MILP in optimization/); two-stage decomposition (investment LP on typical days → operation LP on full chronology); hierarchical network (looped primary + branched secondary); ε-constraint Pareto; MPC with NN acceleration + LP fallback; 制冷段闭环窗口（2026-08-10：C7 季节感知舒适带 op/MPC 共享工厂 + MPC 投资解容量注入 + window="cooling" 峰值制冷周）; 气象预报输入抽象（2026-08-12：WeatherForecastProvider 协议 + Oracle/Biased 实现 + TFT decoder 未来气温输入）; 18 numbered constraints (C1–C18) + auxiliary factories registered per stage (`optimization/constraints/`, see `thermanexus/optimization/CLAUDE.md`); DemandSource ABC; Scenario JSON self-contained single-file; composer is the sole external-data injection point, materialised as two reproducible SQLite+LFS databases (xauat weather + CNKI national statistics); per-building thermal params (2026-08-10 spec: 24 Tier-1 columns — envelope/terminal/schedule/DHW/hydraulics — generated by building_factory Step 6, static values stored + time-varying curves rebuilt deterministically from per-building `schedule_seed` via `contracts/schedule.py`; meta `building_stats` zone aggregates prepared for future LP consumption, formulas untouched); 第四代供热（4GDH）低温网 + 双向流（2026-08-17：双温网 110/70°C + 60/35°C，产消者反向注入，低温旁通，C19 约束工厂，algorithm/22）; 全季节动态仿真（2026-08-17：投资 LP → 运行 LP → thermasim 2R1C → 后处理五阶段 pipeline，algorithm/23）; 管道老化 + 热源衰减（2026-08-17：CJJ/T 185 四级分级，燃气电厂 5yr→50% 衰减，利旧决策三选项）; 源荷匹配综合指数（2026-08-17：matching_report MatchingReport 统一匹配度/过欠热/峰谷差）; 以电定热调峰（2026-08-17：电网交互约束 C11b + 电价响应目标）; 管造价模型（2026-08-22：`1.9829·D^1.2` 幂律，行业基准拟合 R²=0.997/MAPE=6.8%，替代旧线性 `600+2.0·D`）; 二次网规划（2026-08-23：intra-zone 配热管网 NSGA-II 启发式——每 zone 独立优化管段取舍（二元）+ 管径选择（离散 8 档 DN），MST 连通性修复，代理模型（MLP）加速 LP 评估（<1ms vs ~30s），C8/C20/C18b 约束工厂激活，`PipeDef.level` 区分一二级网）; 赛题数据报表体系（2026-08-22：31 张 CSV 覆盖全评分点，28 表有数据，`uv run python -m thermanexus.data_export`）。

## Solver Scale

See [README.md](README.md) §求解规模. Default: |I|=8–14, |S|=2–5, |Z|=4–6. Investment LP <20s, Operation LP 30–120s, MPC LP <0.5s.

## Dev Commands

```bash
uv sync                              # install all deps
uv sync --group dev                  # include ruff, mypy, pytest
uv run pytest -v --cov=thermanexus --cov-report=term-missing
uv run ruff check thermanexus/ thermasim/ contracts/ composer/ orchestration/
uv run mypy --strict thermanexus/ thermasim/ contracts/ composer/ orchestration/
cd frontend && npx tsc --noEmit     # TypeScript type check
uv run uvicorn orchestration.api.main:app --reload  # start orchestration API（唯一后端 :8002）
cd frontend && npm install && npm run dev  # start frontend
uv run python -m composer compose 西安       # run composer for one city
uv run python -m composer tile 西安          # generate pmtiles for one city
docker compose up                    # production
scripts/start_dev.sh                 # 一键启动开发环境（orchestration :8002 + frontend）
uv run pdoc thermanexus/therasim/ contracts/ composer/ orchestration/ -o docs/api/  # auto-generate API docs (open docs/api/index.html)

# 赛题场景运行
uv run python -m thermanexus                       # 运行全部三场景
uv run python -m thermanexus --scenario virtual-south-001  # 单场景
uv run python -m thermanexus.competition --all     # 全管线 + 报告 + 数据表

# 赛题数据报表导出（31 张 CSV）
uv run python -m thermanexus.data_export            # 导出全部
uv run python -m thermanexus.data_export --tables scenario_config capacity_allocation  # 指定表
uv run python -m orchestration.experiments.pipe_cost_calibration --fit-only  # 管造价校准

# NN 训练（离线，合成数据阶段）
uv run python -c "from thermanexus.control.forecast import train_tft; train_tft(None, None, 'models/load_forecast.onnx', epochs=1)"
uv run python -c "from thermanexus.control.train import train_mpc_policy; train_mpc_policy(None, n_samples=200, output_path='models/mpc_policy.onnx', epochs=1)"
```

## Code Conventions

- Python: PEP 8, NumPy docstrings, UTF-8 LF, 4-space indent, ruff (E/F/I/N/UP/B/SIM/C4)
- TypeScript: strict, noUncheckedIndexedAccess, noUnusedLocals, no `any` without justification
- Git: Conventional Commits, small commits, no secrets, env vars for credentials
- Bump version on every functional change (pyproject.toml, frontend/package.json)
- CI: `ruff check` + `mypy --strict` + `pytest --cov-fail-under=80` + `tsc --noEmit`

## Troubleshooting — Common Pitfalls

### Platform startup

| Symptom | Cause | Fix |
|---------|-------|-----|
| Frontend "Failed to fetch" | `lib/api.ts` 的 `BASE` 未设为 `"/api"`（或直连地址端口不是 8002）; browser-side `localhost` points to client machine | Configure Next.js rewrites (`next.config.ts`) to proxy `/api/*` → orchestration backend (:8002); `BASE` in `lib/api.ts` must be `"/api"`（重端点如 pareto 用 `NEXT_PUBLIC_API_URL` 直连） |
| Scenario not found (404) | Scenario JSON filename differs from `meta.id` inside file (e.g. `default.json` vs `xian-001`) | Rename files to match `meta.id`: `data/derived/xian-001/scenario.json` etc. |
| `assemble_model_input()` missing arguments | API route calls pipeline with only `config`; function requires `weather` + `demand_dict` too | Full pipeline: weather → demand → clustering → slice to typical days → `assemble_model_input(config, weather, demand_dict, cluster_result)` |
| `SolveResult` is not subscriptable | API route uses dict access (`inv_result["status"]`) on dataclass | Use attribute access: `inv_result.status`, `inv_result.objective` |
| `No value for uninitialized VarData x_new[...]` | `x_new` added AFTER `_build_base_model` dispatches capacity constraint; constraint references default `x_capacity` (1e9) instead | In `build_investment_model`, delete old `capacity_limit` and rebuild with `x_new`; re-apply siting bounds |
| Pydantic response fields in snake_case | Schemas lack `alias_generator`; frontend expects camelCase | Add `model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)` to response models |

### NN 训练 gotchas

- **ONNX opset 版本**: PyTorch 2.13 默认 opset 18，使用 `opset_version=18`（不要用 17）
- **fp16 量化**: `onnx.helper.convert_float_to_float16` 在 ONNX 1.22+ 已移除，需用 `onnxconverter_common.float16.convert_float_to_float16`
- **TFT 特征维度**: pytorch-forecasting 自动添加 `encoder_length` 静态特征，推理时特征数可能比训练时多 1。导出时将特征名写入 ONNX metadata，推理时按 `x_reals` 顺序堆叠
- **fp16 在 attention/GLU 节点上的兼容性问题**: TFT 的 multihead_attn 和 glu 子图在 fp16 下 ORT 可能报 type mismatch，必要时保持 fp32 导出
- **超参配置**: 训练超参在 `data/config/training.yaml`，修改后立即生效
- **合成数据 vs LP 数据**: 当前阶段 1 用合成数据（正弦+噪声），阶段 2 替换为 LP 完美调度 + 噪声注入

### Data pipeline gotchas

- **Full-season → typical-day slicing**: Investment LP must use only clustered typical days (288h for K=12), not full season (3648h). After `select_typical_days()`, slice `demand_dict` and `WeatherData` to medoid-day timesteps before calling `assemble_model_input`.
- **`ModelInput.slice_time()` 传播 `cooling_mask`**: 0.1.42 修复——此前 MPC 48h 子切片丢 mask（None → C7 制冷带/_cooling_gate 静默不激活）。改切片/调用路径时勿丢该字段（[T] 段切片）。
- **`techno_economic.json` does not exist**: `scenario_to_config(scenario)` works without it — `TechnoEconomicConfig` is optional (default `None`). Technology params are embedded in each scenario JSON.
- **逐栋热工参数四层链路**: building_factory Step 6 生成 → gpkg `_BUILDING_COLUMNS_FRONTEND`（43 列）→ `BuildingSpec`（25 新字段）→ `composer_bridge._COLUMN_MAP`——字段名五处必须一致。**None 语义 11 字段**（tn_C/thermal_mass/internal_gains/persons/dhw_unit/schedule_seed/design_flow + 蓄冷 4 字段 cold_storage_capacity_MWh/power_MW/rte/cop，2026-08-12 制冷全链）缺列保持 None → 查表回退/零容量；tn_C 绝不可进 bridge `_DEFAULTS`（否则 industrial 缺列被硬塞 20.0）。时变曲线存 seed 不存曲线（`contracts/schedule.py`：occupancy/DHW Σ=24 守恒/质调节 t_g(t_w) 由 6 参数推导）。
- **building_stats 聚合口径**: meta.json 的 `design_heat_load_kW` 用 qf 按 building_type 分类型查附录 6-1（已含 5% 管网损失不重复加）；`dhw_avg_load_kW` 用 T=24h/tl=5°C 简化（办公/商业低估 2.4–3×，`dhw_T_h` kwarg 可覆盖）；kr 按附录 6-4 人数插值。优化层未消费（LP 零改动）；未来接 npz 时在 `_write_matrices` 加数组。
- **pytest 原生段错误（256 核机器）**: sklearn KMeans（legacy `_place_substations` 400k 点）在 pytest 进程内与 OpenBLAS 线程池叠加可致 libgomp 段错误（崩溃帧无 Python 帧、非确定性）。已由根目录 `conftest.py` 设 `OMP_NUM_THREADS=32` + `OPENBLAS_NUM_THREADS=64` 守卫（setdefault，不覆盖显式设置）。若仍复现，先确认新 conftest 生效；独立脚本运行不受影响。

### Cross-stack contract

- Pydantic `snake_case` → JSON `camelCase` is handled by `alias_generator=to_camel` in `orchestration/api/schemas.py`. New response models MUST include this config.
- `frontend/types/scenario.ts` and `orchestration/api/schemas.py` must stay manually synced. When adding a field, update both files.

### External statistical database gotchas

- Same-key indicator across databases (e.g. 01 与 04 都有"城市建成区面积") is intentional — different statistical calibers. Composer per `COMPOSER-FIELDS-TO-USE.md` priority, never average the two.
- 02 县城库地域列是**省级汇总** (regions.level = '省'), not counties/cities — filter on `level` before mapping.
- 05 人口普查是**普查年**粒度 (2000/2010/2020 only) — only for coarse cross-checks against 01/04.
- Units are mixed (万千瓦时 vs 亿千瓦时 differ by 10⁴). Always read `indicators.unit` before arithmetic.
- `obs_values.value IS NULL` represents a missing cell in the original CSV — not zero.

## Document Index

Full index: [DOCMAP.md](DOCMAP.md).
