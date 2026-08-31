# MPC ↔ ThermaSim 闭环联动设计

> 子项目 2（HANDOFF 2026-08-04 17:30 的 Next Steps 第 2 项）
> 日期：2026-08-04 · 状态：设计已确认（含 subagent 评审修订），待实现计划
> 关联：algorithm/09（MPC 鲁棒性验证）、`thermasim/api/server.py`、`thermanexus/control/mpc.py`

## 1. 背景与问题

**设计意图**（algorithm/09）：MPC 在简化模型（1R1C）上设计、在异构高保真模型（2R1C + 非线性水力学）上验证——这是 MPC 鲁棒性验证的基础。

**探索发现（vs HANDOFF 假设）**：

| 项目 | HANDOFF 假设 | 实际现状 |
|------|-------------|---------|
| thermasim_client 调用方 | 零调用方 | `/validate` 已接真实闭环（6ab34d0 已合并）：`_run_thermasim_closed_loop` 实际调用 init/step |
| client `capacities` 不一致 | 发无消费者字段 | 已消失（当前 client 无此字段，docstring 已注明） |
| 新主路径 `city` | 可直接使用 | **不可用**：`data/derived/xian-001/` 无 sources/pipes/storage/network.json → `assemble_sim_spec` 回退 `default_design`（1 台默认锅炉，非真实设计） |
| 旧路径 scenario_id | deprecated | 实际可用但**退化**：xian-001 `heat_source_sites` 为空 → `scenario_to_sim_spec` 产生**零热源** SimSpec |
| `/mpc/run` | 自闭环 | 确认：1R1C 进程内状态推进，从不发 HTTP |

**关键断层（HANDOFF 未记录）**：
1. `write_derived` 零调用方——"optimize → write_derived → thermasim 读回"设计链从未接通
2. `scenario_to_derived` 依赖 `scenario.heat_source_sites`（xian-001 为空）→ 即使有 LP 容量解也无法直接生成 derived；LP 结果 capacities 形状为 `{tech: {zone: MW}}`（LP 域 MW，见 §4 实证），与 `{site_id: capacity_MW}` 期望不符，缺物化/转换步骤
3. `/validate` 闭环从未端到端跑过（thermasim :8001 未起；即使起了 SimSpec 也退化）——**因此隐藏了 P0-1 单位 bug**
4. LP 结果实际存在：`data/derived/xian-001/results/investment_xian-001.json`（coal_chp/gas_boiler/biomass_boiler × 13 zones，MW）

## 2. 目标与非目标

### 目标

1. **单位域实证与修复**（评审 P0-1/2/3，修正版见 §4）：LP 全链路 = MW 域（2026-08-05 实证）。三个 P0 的实际内容：`_mpc_capacities` 用单站上限当 fleet 装机致 LP infeasible 静默 fallback（P0-3）；`_update_building_state` 单位 bug 致 6574°C 预测（P0-2，本子项目不修根因只换观测源）；边界 MW→MW 直接下发无换算（P0-1）。修复：`_mpc_capacities` 无界化；闭环断言 LP status 显式报错；响应 indoor_temp 用观测值
2. **补全 derived 链**：LP 结果 + scenario → 物化 heat_source_sites → 写 derived 四 JSON → thermasim 新主路径（`city` + `scenario_id`）可模拟真实 xian 设计
3. **MPC 闭环接入 thermasim**：`/mpc/run` 新增 `simulation: "thermasim"` 模式，每步 dispatch → ControlCommand → `/simulate/step` → Observation 回喂 MPCState（替换 1R1C 状态推进）；响应 `indoor_temp` 用观测值构造
4. **同源气象**：编排层统一装配天气，MPC 侧（demand/ModelInput）与 thermasim 侧（WeatherProfile + 72h 预热）同源，控制变量成立
5. **E2E 验证**：起 thermasim 真服务跑通 xian-001 闭环，产出真实物理轨迹（答辩数据来源）

### 非目标（YAGNI 排除）

- 前端 MPC 页改动（子项目 1 模式：先 API 后 UI）
- 答辩对比脚本（P2 答辩排练时复用 orchestration 做）
- `storage_commands` 下发（xian 无储热；有储热场景留 TODO 注释）
- `/optimize` 后主动刷新 derived（懒物化已自洽；留 TODO）
- thermasim 不可达时的回退（用户明确：不做回退，显式报错）

## 3. 架构

**新增独立子包 `thermanexus/orchestration/`**（依赖 `data/` + `forge/` + `control/`，无环；api/ 薄路由依赖它）：

```
thermanexus/orchestration/
├── __init__.py          ← 公开 API：run_mpc_closed_loop, assemble_closed_loop_inputs
├── mpc_closed_loop.py   ← 闭环循环 + SimulatorBackend protocol（零 HTTP）
└── assemble.py          ← 同源天气装配 + derived 懒物化 + WeatherProfile 构造
```

```
api/ 侧装配（orchestration/assemble.py，依赖 data/，thin）
  scenario → config
  weather ← load_weather（真实气象，与 /validate 同源）
  demand ← generate_demand_profiles(zones, weather)
  ModelInput ← assemble_model_input(config, weather, demand)
  model_inputs[t] ← slice_time(t, t+horizon)
  WeatherProfile ← 72h 前置（季节末）+ n_steps 窗口（同源）
  derived 懒物化（缺失则 scenario + LP 结果 → 四 JSON 写盘）
                              │
                              ▼
  闭环（orchestration/mpc_closed_loop.py，零 HTTP，仿真器接口注入）
    run_mpc_closed_loop(controller, backend, initial_state, inputs)
    每步: step() → dispatch → ControlCommand(zone 聚合，MW→MW 无换算)
          → backend.step(command) → Observation
          → Observation → MPCState 回喂（替换 1R1C 推进）
          → indoor_temp 用观测值（不信任 T_indoor_pred）
                              ▲
                              │
  api/ ThermasimBackend（HTTP 适配器，唯一碰 httpx 处）
    init(city, scenario_id, weather_profile) → POST /simulate/init
    step(command) → POST /simulate/step
```

### 依赖规则

- `orchestration/` 依赖：`data/` + `forge/` + `control/` + `contracts`（全部现成方向，无环）
- `control/` 不 import `data/`/`forge/`——装配在 orchestration/，闭环循环只消费装配好的输入
- `api/` 依赖 orchestration/ + thermasim_client（backend 实现 SimulatorBackend）
- 零 HTTP 进入 orchestration 核心：SimulatorBackend 是 protocol，HTTP 实现由 api/ 注入
- CLAUDE.md 依赖图需更新（§架构）

## 4. 单位域实证与修复（评审 P0-1/2/3，2026-08-05 修正版）

**实证结论（2026-08-05 交叉验证，取代初版"kW 域"论断）**：LP 全链路运行在 **MW 域**。初版 spec 依据首轮评审的"kW 域"结论引入三处换算（Task 1 ×1000 / Task 2 ÷1000 / Task 3 ÷1000）——经 C1 merge gate 实证全部方向错误，已撤销。

| 证据（实测 xian-001） | 数值 | 判定 |
|---|---|---|
| `demand_dict` 原始值 (t0, zone0) | 1,820,795 | **kW**（Building1R1C 返回 kW/栋聚合） |
| `ModelInput.demand` (t0, zone0) | 1820.8 = ÷1000 | **MW** |
| `ModelInput.demand` 全区峰值总量 | 71,830 | MW = 71.8 GW ✓ 城市级量级；kW = 71.8 MW ✗ 荒谬 |
| investment capacities/dispatch（coal zone0） | 2773.6 | 与需求同域自洽 → **MW** |
| 物理交叉验证：供热面积 ~2.4 亿 m² × 热指标 40-60 W/m² | 17-26 GW | 与 71.8 GW（模拟偏大 ~2-3×，1R1C 参数保守）同量级 |

根因：`data/pipeline.py:171-176` 注释 **"generate_demand_profiles output is in kW ... LP treats all energy quantities as MW" 是正确的**；首轮评审被自身"kW 域模型内自洽"误导（把模型内一致性当物理现实，未做城市总量级交叉验证）。`_update_building_state` 的 6574°C 是**另一个** bug（kW 当 MW 喂入 1R1C，真实存在，见修复点 5）。

### 修复点（修正版）

1. **`_mpc_capacities` 无界化（P0-3）**：`max_load_mw`（coal 300 / gas 200 / biomass 50，**单站技术上限**）被当作 fleet 装机使用 → 3 源 550 MW < zone 需求 1820 MW → LP infeasible → 静默等分 fallback。**正确修复：回退 1e9 无界**（SourceParams 存在与否均无界），注释说明 max_load_mw 语义（单站规格非装机；fleet 装机正确来源 = 投资解 results，注入留 TODO）。MPC 操作 LP 物理正确性由 C2 热平衡（调度=需求）保证，fleet 容量约束不在"MPC 鲁棒性验证"核心
2. **闭环断言 LP status（P0-3 后半，不变）**：thermasim 模式下 MPC step 的 LP 非 optimal（含走 `_fallback_dispatch` 的情况）→ 显式报错（500，detail 含时间步与状态），**不静默**。internal 模式保持现有 fallback 行为（向后兼容）
3. **响应 indoor_temp 用观测值（P0-2，不变）**：thermasim 模式 `MPCTimestep.indoor_temp` 用 `obs.zone_indoor_temps` 构造，不信任 `result.T_indoor_pred`（1R1C 预测现有单位 bug 产出 6574°C，修复前不可用）
4. **边界不换算（P0-1 修正版）**：ControlCommand 构造时 `source_setpoints={src: Σ_zone dispatch[src][zone]}`——**MW → MW 直接下发，无 ÷1000**；orchestration 聚合 zone 但单位不动
5. **derived 物化不换算（P1-2 修正版）**：`materialize_derived` 的 `capacities`（MW）→ `SourceSpec.capacity_MW` 直接使用，**无 ÷1000**（初版 ÷1000 会把 2773.6 MW 写成 2.77 MW）
6. **防御断言保留（P1-3 修正版）**：`_LP_UNIT_GUARD_KW = 1e5` 保留，语义修正——LP 域 MW 下单站峰值 < 1e5 为正常；若未来单位漂移成 kW（×1000 泄漏）则峰值 ≥1e5 被拒绝
7. **validate.py 单位不动（P1-5 修正版）**：原代码 `source_setpoints={i: dispatch[i][ti]}`（MW→MW）**正确**——初版 ÷1000 引入 1000× 欠供，已撤销（validate.py 仅保留共享函数迁移）

**范围说明**：`_update_building_state` 根因（kW 当 MW 喂入，6574°C）不纳入本子项目（internal 模式行为保持现状，属 control/ 既有 bug，留 TODO）——注意 internal 模式的 `T_indoor_pred` 现状 6574°C 是前端 MPC 页显示问题，答辩前（P2）需处理。

## 5. derived 链（懒物化）

**输入**：scenario.json（zones 13 + pipes 29 + heat_source_sites 空）
+ `results/investment_{id}.json`（capacities `{tech: {zone: MW}}`，zone 键字符串 "0".."12"；LP 域 MW，见 §4 实证）

**输出**：`data/derived/{id}/{sources,pipes,storage,network}.json`

**物化规则**（orchestration/assemble.py 纯函数，数据流三步）：

1. **sites 物化 + 容量重组**：对每个 `(technology, zone)` 组合，若 `capacities[tech][zone] > 0` → `site_id = f"site_{zone}_{tech}"`（LP 结果是"哪些站点装机"的权威来源；节点 = zone id；`_site_node` 最长前缀匹配对 `site_12_gas_boiler` 正确解析为 "12"）；同时把 `{tech: {zone: MW}}` 重组为 `{site_id: capacity_MW}`（**MW → MW 直接使用，无换算**，含 P1-3 防御断言）。storage 同理（`storage_{zone}_{tech}`；xian 无储热 → 空）
2. **scenario 副本**：构造新 `ScenarioModel`（`model_copy`），`heat_source_sites` = 物化出的 `HeatSourceSite` 列表——**每个 site 必须含必填字段 `id`/`name`/`technology`/`max_capacity_mw`**（P1-2：`name` 如 `f"{tech} 站 {zone}"`，`max_capacity_mw` = LP 容量，`scenario_to_derived` 缺键时兜底用）
3. **写盘**：调 `thermanexus/forge/derived_writer.py` 的 `write_derived(scenario_copy, capacities_MW, out_dir)`（已有，零改动）——其内部 `scenario_to_derived` 的 sites 遍历 + `_resolve_source_params` 合并逻辑（默认表 + catalogue + override）照常工作。pipes/network 直接取 scenario 既有值（pipes from_node/to_node = zone ids，实测 "0".."12"，engine 网络节点一致）

**触发**：`simulation: "thermasim"` 模式启动时，若 `data/derived/{id}/` 四 JSON **任一缺失**（P2：`load_derived` 对缺失文件静默兜底，只查一个文件会静默退化为 default_design）→ 懒物化写盘（缓存供后续复用）；全部存在则跳过。不改变 `/optimize` 契约。

**容错**：缺 `results/investment_{id}.json` → 404（detail 说明先跑 `/optimize` 生成投资解）；物化失败 → 500（不静默）。

## 6. 闭环循环细节

```
每步循环（orchestration/mpc_closed_loop.py）：
  for t in range(min(n_steps, len(model_inputs))):     # P1-4 封顶，防 IndexError
      result = controller.step(state, t, model_input=model_inputs[t],
                               weather=model_inputs[t].T_ambient[:horizon])  # P2: NN 模式退化修复
        # LP/NN 模式内部逻辑不动（LP 非 optimal → 闭环层报错，见 §4.3）
      command = ControlCommand(
          timestep=t,
          source_setpoints={src: Σ_zone dispatch[src][zone]},  # MW→MW 无换算（§4 修正版）
          # storage_commands 空——xian 无储热；有储热场景留 TODO
      )
      obs = await backend.step(command)            # POST /simulate/step
      state = MPCState(
          T_indoor=[obs.zone_indoor_temps[z] for z in zone_ids],   # P1-1: Pydantic 属性是 snake_case
          soc=[obs.storage_soc.get(s, prev) for s in storage_ids],
          T_out_recent=state.T_out_recent,          # 维持（TFT 输入）
      )
      trajectory.append(result)
      timestep_payload.indoor_temp ← obs.zone_indoor_temps（P0-2：不信任 T_indoor_pred）
```

### 关键决策

1. **初始状态来源**：`backend.init()` 返回 warm-up（72h）后的初始 Observation（含 `zone_indoor_temps`，engine warm-up 以零 setpoint 自由运行）→ 用其构造 `initial_state.T_indoor`（真实热惯性初始条件），替换"comfort 中点"拍脑袋
2. **时间线对齐**：WeatherProfile = 72h 前置（季节末）+ n_steps 窗口，`dt_min=60`（与 LP/MPC 小时级一致）；command `timestep=t` 对应仿真天气 idx 72+t（engine `_timestep` 每步 +1、`min(_timestep, T-1)` 索引，已核实）。复用 `/validate` 的 `_shifted_weather_profile` 模式——**抽到 orchestration/ 共享**（`routes/validate.py` 改为引用，同 commit 修 P1-5 单位 bug）
3. **不做回退**：thermasim 不可达/契约错误 → 专用异常 `ThermasimUnavailableError` 映射为 `503`（detail 含失败原因），不降级 internal。`simulation: "thermasim"` 是显式请求，静默降级会产出不可信数据（答辩风险）
4. **响应零 schema 变更**：无回退 → 无回退标记 → `MPCLog` 不动 → 无 `frontend/types/scenario.ts` 同步。请求参数 `simulation` 已显式

### SimulatorBackend protocol

```python
class SimulatorBackend(Protocol):
    async def init(self, *, city: str, scenario_id: str,
                   weather_profile: WeatherProfile) -> Observation: ...
    async def step(self, command: ControlCommand) -> Observation: ...
```

`thermasim_client.py` 扩展为 `ThermasimBackend`（实现 protocol，唯一碰 httpx）：
- `init` → `POST /simulate/init`（body 含 **`city`** + `scenario_id` + `weather` + `dt_min=60`——**必须显式断言请求体含 city**，否则静默走退化旧路径）
- `step` → `POST /simulate/step`

## 7. API 契约

```
POST /mpc/run
Request:  {"scenario_id": str, "n_steps": int, "mode": "lp"|"nn",
           "simulation": "internal"|"thermasim"}     # 新字段，默认 "internal"
Response: MPCLog（零 schema 变更）
行为：
  - internal（默认）：现状完全不变（1R1C 进程内闭环）
  - thermasim：orchestration 装配 + 闭环；
    - thermasim 不可达/契约错误 → 503
    - MPC LP 非 optimal（走 fallback）→ 500（detail 含时间步）
    - 缺 results / 物化失败 → 404 / 500
```

## 8. 测试策略

| 层 | 方式 | 覆盖 |
|----|------|------|
| orchestration 单测 | fake backend（内存仿真器实现 SimulatorBackend：warm-up 返回给定 Observation、step 按 command 返回观测） | 闭环循环、状态回喂、天气对齐、derived 懒物化（临时目录）、物化规则（MW→MW 无换算、site_id 构造、**name 字段**、防御断言）、**ControlCommand zone 聚合正确（P0-1 修正版）**、**indoor_temp 来自观测而非 T_indoor_pred（P0-2）**、n_steps 封顶（P1-4） |
| control/ 单测 | 现有 test_mpc.py 扩展 | `_mpc_capacities` 单位修复后真实场景 LP 可行（不再 fallback）（P0-3） |
| api 测试 | mock 装配/backend | `simulation=thermasim` 正常路径；503 路径（backend 抛 `ThermasimUnavailableError`）；**请求体含 city 断言（P2-6）**；默认 internal 不变 |
| E2E（手动/脚本） | 起 thermasim :8001 真服务 → `/mpc/run simulation=thermasim` | 真实 2R1C 闭环轨迹（答辩数据来源；LP mode 168 步约 15+ 分钟，预留） |

## 9. 决策记录

| 决策 | 选择 | 理由 |
|------|------|------|
| SimSpec 来源 | 补全 derived 链（LP 结果 + scenario → 物化 → write_derived → 新主路径） | 架构正确：设计语义 = LP 解落盘为 derived；非 default_design 或退化旧路径 |
| 编排层形态 | 独立子包 `thermanexus/orchestration/` | 装配 + 闭环是"MPC 鲁棒性验证"整体能力（答辩/benchmark 复用）；依赖方向干净；独立可测（注入 fake backend） |
| 闭环循环归属 | orchestration/ 内（零 HTTP，SimulatorBackend 注入） | control/ 禁 import data/，闭环消费装配好的输入；HTTP 唯一接触点在 api/ |
| 气象 | 同源真实气象（load_weather，与 /validate 同源）；编排层统一装配分发 | 控制变量成立：两边物理不同但输入同源 |
| 单位域 | 实证为 MW 域（§4 修正版）：`_mpc_capacities` 无界化 + 边界不换算 + 防御断言 | 初版"kW 域"论断（首轮评审）经 C1 merge gate 实证错误——模型内自洽≠物理现实；不修则验证数据不可信（6574°C 预测 / 静默 fallback 调度） |
| `_update_building_state` 根因 | 不纳入（internal 模式行为保持现状，留 TODO） | 属 control/ 既有 bug；internal 模式不阻塞 thermasim 模式（观测值替代）；答辩前 P2 处理 |
| 回退 | 不做（thermasim 模式不可达 → 503；LP 非 optimal → 500） | 显式请求 + 静默降级产出不可信数据（答辩风险）；用户明确 |
| 响应标识 | 不加（schema 零变更） | 无回退即无回退标记需求；请求参数已显式 |
| 挂载位置 | `/mpc/run` 加 `simulation` 参数（默认 internal） | API 面最小、保兼容、前端 MPC 页将来可切换真仿真 |
| derived 触发 | 懒物化（闭环启动时四 JSON 任一缺失则生成） | 端点自洽，不改变 /optimize 契约；防 load_derived 静默兜底 |
| initial state | 用 init 返回的 warm-up Observation 构造 | 真实热惯性初始条件（优于 comfort 中点拍脑袋） |

## 10. 关联文件

- 新建：`thermanexus/orchestration/{__init__,mpc_closed_loop,assemble}.py`、`tests/test_orchestration/`
- 修改：
  - `thermanexus/api/thermasim_client.py`（ThermasimBackend：init 发 city）
  - `thermanexus/api/routes/mpc.py`（simulation 参数 + 503/500 映射）
  - `thermanexus/api/schemas.py`（MPCRequest.simulation 字段）
  - `thermanexus/api/routes/validate.py`（`_shifted_weather_profile` 抽到 orchestration 共享 + **dispatch ÷1000 单位修复 P1-5**）
  - `thermanexus/control/mpc.py`（`_mpc_capacities` ÷1000 单位修复 P0-3）
  - `tests/test_api.py`（或 mpc 测试文件）、`tests/test_mpc.py`（_mpc_capacities 单位用例）
  - `CLAUDE.md`（依赖图 + thermanexus/api/CLAUDE.md 模块清单）
- 复用零改动：`thermanexus/forge/derived_writer.py`、`contracts/sim_spec.py`（`_resolve_source_params`、`_site_node`）、`thermasim/api/server.py`（新主路径已存在）

## 11. 后续 TODO（不进本子项目）

- `/optimize` 成功后主动刷新 derived（当前懒物化已自洽）
- 有储热场景的 `storage_commands` 下发
- `_update_building_state` 单位根因修复（internal 模式 6574°C 问题，答辩前 P2 需处理）
- 答辩对比脚本（MPC 内部 vs thermasim 闭环）——P2
- 前端 MPC 页切换真仿真展示
