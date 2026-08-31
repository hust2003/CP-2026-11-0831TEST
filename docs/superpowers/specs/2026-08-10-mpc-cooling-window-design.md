# MPC 制冷段闭环窗口接入设计——夏季代表时段闭环 + 溴化锂调度（层 2 收尾）

> 前置：层 2 已交付——运行 LP 制冷段（wuhan 8784h 供暖年装配 optimal，0.1.39-2）、
> 溴化锂容量投资（0.1.41）、需求侧 COP 折算（`generate_annual_demand`：
> `demand = max(-net_heat_demand, 0) / absorption_cop`——符号反向 + 需求侧单次折算，
> 源侧机组 1:1，避免双重计数）。
> 本设计 = 层 2 spec §2.4 收尾 + 独立审查（2026-08-10）确认的三项实质修复：
> ① 制冷门控 mask 切片传播；② MPC 容量注入（完成既有 TODO）；③ C7 季节感知舒适带（op+MPC 同步）。

## 1. 背景与缺口

- **现状**：`orchestration/core/assemble.py::assemble_closed_loop_inputs`（:202）只按
  `heating_season` 加载气象（:256-262）——MPC 闭环窗口仅供热段，制冷段未接。
- **独立审查确认的三个实质缺口**（spec 审查 subagent，2026-08-10）：
  1. **mask 传播**：`contracts/model_input.py:240 slice_time` 不传播 `cooling_mask` →
     MPC 48h 切片 mask=None → `_cooling_gate`（:47-49）静默 no-op。工厂已注册
     （OPERATION_CONSTRAINTS，_registry.py:141），**真阻塞是切片传播**。
  2. **容量无界**：`thermanexus/control/mpc.py:20-35 _mpc_capacities` 将全部源容量
     fix 为 1e9（既有 TODO："fleet 容量正确来源 = 投资解 results"）。
  3. **C7 无季节感知**：`_comfort.py:33-37` 无条件 `comfort_T_min/max`（wuhan 18-22°C）——
     冷却设定 `cooling_setpoint_c=26°C` 只进需求生成，从不进 C7 约束。
- **范围**（用户决策）：wuhan 先行，chengdu 随同；LP 模式，NN 预留接口。

## 2. 设计

### 2.1 窗口与数据流

```
run_mpc_closed_loop_pipeline(scenario_id, n_steps, mode, window="heating"|"cooling")
  ├─ assemble_closed_loop_inputs(..., window="cooling")
  │    ├─ load_weather(full_year=True)              # 供暖年序列（wuhan 8784h）
  │    ├─ cooling_demand=true → generate_annual_demand   # 需求侧已含 COP 折算
  │    ├─ cooling_mask 切片（复用 data/pipeline.py:693 逻辑）
  │    ├─ window_start 偏移：现有切片从 t=0 起（assemble.py:275-277），
  │    │    夏季窗口按峰值制冷周起点偏移（shifted_weather_profile 已支持，assemble.py:141）
  │    └─ 峰值制冷周：制冷段内 max 需求（逐区需求之和）所在 168h 窗口（含预热，B1 状态注入语义同供热段）
  └─ run_mpc_closed_loop(controller, backend, ...)  # 主循环不动，n_steps=168
       └─ controller.step → _step_lp（48h LP，冷却约束见 2.2）
```

- **守卫**：`window="cooling"` 且 scenario 无 `cooling_demand`（如 xian）→ `ValueError`，
  明确报错而非静默按供热语义运行。
- 供热段路径零改动（`window` 默认 "heating" 时行为与现状逐位一致）。

### 2.2 MPC LP 冷却约束（`_step_lp` 的 48h LP）

- **冷却门控生效前提（修复①）**：`slice_time` 传播 `cooling_mask`（按 `[start:end]`
  正确切片）——否则 `_cooling_gate` 静默 no-op，溴化锂不受制冷段门控。
- **容量注入（修复②，完成既有 TODO）**：`_step_lp` 注入投资解容量（**全部源**：
  供热源 + 溴化锂），替换 1e9 无界 fix——MPC 调度受真实容量约束，
  供热段 MPC 同步受益（调度更真实）。
- **C7 季节感知（修复③，共享工厂）**：`_comfort.py` 按制冷段切换舒适带——
  供热段 `comfort_T_min/max`（wuhan 18-22°C）不变；制冷段 `cooling_setpoint_c`（26°C）
  ± 带宽。op LP 与 MPC 同工厂同步修复（用户决策）。
- C2 热平衡：制冷需求负向进入（已实现）。
- `_cooling_gate`：溴化锂仅制冷段出力（已实现，依赖修复①的 mask 传播）。
- 溴化锂调度验证点：闭环出力非零、不超注入容量、COP 已含于需求侧（无双重计数）。

### 2.3 闭环运行

- `window="cooling"` → 强制 `mode="lp"`（NN 预留，见 2.4）。
- 状态注入：B1 语义继续——`t_indoor_init` 由 backend 预热**观测注入**
  （closed_loop.py:70-78，非设定值直接注入）；夏季窗口初值语义为冷却设定（26°C）附近。
- `run_mpc_closed_loop` 主循环不改（168 步 × LP <0.5s ≈ 分钟级墙钟）。

### 2.4 NN 预留接口

- `window` 参数位落位；`mode="lp"` 强制逻辑。
- 文档注记：夏季 NN 需制冷段训练数据（TFT + 策略网络）重训后接入，本轮不实现。

## 3. 验收

1. `tests/test_mpc.py` 新增制冷段用例：冷却模式 48h LP（C7 制冷带 + `_cooling_gate` +
   溴化锂调度 + 容量注入），wuhan 最小 fixture。
2. wuhan 实测：峰值制冷周 168h 闭环——溴化锂被调度（非零出力、不超注入容量）、
   舒适违规 0（以制冷带 26°C ± 带宽衡量）、室内温度在带内。
3. chengdu 随同：同机制参数差异验证。
4. **op LP 联动**：C7 季节感知修复后 wuhan op 全季重跑（数字更新 + 报告注记——
   原 4.96 亿含夏季错误舒适带痕迹）。
5. 明确**不做**（本轮）：op LP 同窗对照、NN 制冷重训、validate 全季联动。

## 4. 风险

- mask 传播 / 容量注入 / C7 季节感知为共享代码改动——需全量测试回归（~2000 用例）。
- wuhan op 全季数字变化（C7 修复）——文档注记 + 重跑预算（~1.6h SLURM）。
- 峰值制冷周选取口径（max 需求周，逐区需求之和）——与 op LP 制冷段边界一致
  （`cooling_mask` 同源）。
- wuhan 实测墙钟：168 步闭环含预热，LP <0.5s/步，预算 <30min（小规模验证，无需 SLURM；
  若超预算改 sbatch 提交）。

## 5. 实测结果（2026-08-10 回填）

- **op 全季（C7 季节感知修复后重跑，SLURM job 3733）**：wuhan-001 全季运行 LP
  objective **3.43 亿**（旧 0.1.39 口径 4.96 亿 / 0.1.41 修复前 5.09 亿——旧值均含
  夏季错误舒适带导致的过度制冷）；舒适违规 0（指标侧原误计 86112 已修复——planning.py
  与约束同源同式）；溴化锂 941.1 GWh 全部在制冷段（门控生效）；solver 1297 s。
  §3 验收 4（op LP 联动）达成。
- **MPC 制冷段闭环——LP 侧完成、168h 全闭环阻塞**（§3 验收 2 如实状态）：
  - LP 侧：48h 冷却窗口 step-0 溴化锂 68.2 MW 被调度；门控/制冷带/容量注入由集成
    测试钉死（tests/test_mpc_cooling.py）——LP 侧结论成立。
  - 168h 峰值制冷周闭环**阻塞**：thermasim 无制冷楼宇物理——HeatSourceModel/
    radiator 恒注入热量，溴化锂制冷出力被当供热注入 → 室内温度越出制冷带（实测
    99.3% zone-step 违规）→ 闭环 LP 中段不再 optimal（status=fallback）→
    run_mpc_closed_loop 抛 RuntimeError（closed_loop.py:128-131，不静默回退）。
    scripts/mpc_cooling_verify.py 三态语义（blocked/ok/failed）+ 诊断 JSON
    （data/derived/mpc_cooling_verify_wuhan.json）已就绪，**后续任务：thermasim
    制冷楼宇物理**落地后闭环自动转绿（先跑 verify 脚本，断言转正后按 §3 验收 2 收口）。
- **chengdu 随同**（§3 验收 3）：机制共享未单独复测，随 sim 制冷物理落地一并验证。
- **明确未做**（本轮边界，与 §3 验收 5 一致）：op LP 同窗对照、NN 制冷重训。
