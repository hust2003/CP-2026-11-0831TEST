# 层 2：南方制冷模型接入设计——运行 LP/闭环时间范围扩展 + 制冷容量投资

> 日期：2026-08-08（brainstorming 定稿 + subagent 审查 approve-with-changes，F14/F15 修正已整合）
> 前置：层 1 已交付需求侧制冷能力（`cooling_demand` 标志 + `generate_annual_demand` + 供暖年序列数据架构 + 集中供冷口径）。op LP 根治（2026-08-08 spec）是层 2 的前置（运行 LP 时间范围扩展依赖其可行性修复）。
> 实测：wuhan 制冷/供热峰值 0.44、chengdu 0.53（集中供冷口径——仅公共建筑）。
> **术语约定（审查 F3）**：与 op LP spec 一致——"供热季" = 供暖窗口 3648h；"供暖年" = 全年序列 8760h。层 2 将运行 LP 从供热季扩展到**供暖年**。
> **版本批次（审查 F2 钉死）**：0.1.38 = op LP + 水力同批；0.1.39 = 层 2；0.1.40 = 以电定热（调峰部分 0.1.40，弃电部分随层 2）。

## 1. 目标

层 2：**模型接入**——运行 LP/闭环时间范围扩展到非供暖季（含制冷需求），投资 LP 决策制冷容量（溴化锂吸收制冷机组），南方场景（wuhan/chengdu）冷热联供闭环成立。

- **时间范围扩展**：运行 LP 全季（供暖年序列 8760h）含制冷段；MPC 闭环窗口覆盖夏季代表时段
- **制冷容量投资**：溴化锂机组容量决策（投资 LP）——制冷段需求驱动
- **源侧制冷模型**：热源夏季供冷出力（溴化锂 COP 折算——层 1 已实现需求侧，层 2 接源侧）
- **经济性**：溴化锂投资/运行费 + COP 敏感性（实测制冷/供热 0.44-0.53——COP 是关键参数）

## 2. 架构与数据流

```
前置：op LP 根治（两阶段前提成立）→ 运行 LP 全季可行

thermanexus/optimization（运行模型扩展）
  operation.py::build_operation_model——时间范围 = 供暖年（供热段 + 制冷段）
    · ModelInput 扩展：全年 ModelInput（层 1 demand_dict 已全年）
    · 制冷段约束：C2 热平衡制冷需求（负向——溴化锂机组供冷）、C7 舒适
      冷却模式（cooling_setpoint_c）、C14 梯级（制冷品位）
    · 新约束工厂：溴化锂制冷机组（容量/COP/耦合 CHP 余热）

thermanexus/optimization/investment.py（投资模型扩展）
  · 新增制冷容量变量 x_cooling_cap[i,z]（溴化锂机组）
  · 制冷段峰值需求（层 1 demand_dict 制冷段 max）→ 制冷容量约束
  · 经济：溴化锂 CAPEX/OPEX 进目标（新增技术参数）

thermanexus/control/mpc.py（闭环扩展）
  · 闭环窗口覆盖夏季代表时段（MPC 在制冷段运行）
  · 制冷段 C7 冷却模式 + 溴化锂机组调度

contracts/scenario.py
  · 新技术：absorption_chiller（溴化锂机组）——capex/opex/cop/source
  · cooling_demand 场景启用时层 2 全链路激活
```

### 2.1 时间范围扩展（运行 LP）

- 运行 LP 从供热季（3648h）扩展到供暖年（8760h）——层 1 的 `_hy` 气象序列 + 全年 demand_dict 已就绪
- 供热段：现有约束（供暖语义）不变；制冷段：制冷需求进 C2 热平衡（负向），源侧溴化锂机组出力
- **性能（审查 F15 注记）**：T 翻倍线性外推 ~6h 是**估算**——制冷段约束少但 C7 动态仍在；SLURM 墙钟预算 8h + 超时兜底（timeout 后报告 partial/诊断，不空跑）；按 profiling 实测校准
- **op LP 根治前置**：时间扩展前必须两阶段前提成立（否则全季恒 infeasible 状态延续）

### 2.2 制冷容量投资（投资 LP）

- 溴化锂机组（absorption_chiller）：容量变量 + 峰值约束（制冷段 max 需求 × margin）
- 经济参数：capex CNY/MW、opex、COP（默认 1.0 可调——敏感性分析关键）
- 与 CHP 耦合：溴化锂由热源余热驱动（讲座：《供热工程》第七章——热电厂溴化锂夏季制冷）——C9 chp_coupling 扩展或新耦合约束
- **投资典型日链（审查 F14 钉死）**：供热 K 日 + 制冷 M 日拼接——
  - 制冷段聚类：独立 k-medoids（`select_typical_days` 复用）取 M 个制冷代表日（M 初定 2-3，按 profiling 预算定）
  - **C13 季节性储热跨段循环闭合**：拼接后"末制冷日末 SOC → 首供热日初 SOC"的循环链接语义需明确——跨段（制冷→供热）链接沿用 C13 循环闭合逻辑（同衰减率），供热段内部链接不变；**衔接点注记**（供热 K 日 + 制冷 M 日拼接的 cluster_weights 口径——制冷段权重单独归一，不混入供热段峰值兜底）
  - 制冷段峰值兜底：`peak_demand_mw` 扩展（供热段 max 保持现状 + 制冷段 max 单独约束溴化锂容量）

### 2.3 源侧制冷模型

- 溴化锂机组：COP 折算（热源输入 → 制冷输出）——层 1 需求侧已按 `cooling_load / absorption_cop` 折算网络侧热需求；层 2 源侧按同一 COP 建机组
- 与集中供冷口径一致（仅公共建筑需求——层 1 已实现）
- 制冷段热平衡：Σ 溴化锂供冷 = 制冷需求（网络侧）——C2 扩展

### 2.4 MPC 闭环扩展

- 闭环窗口覆盖夏季代表时段（供暖年序列内滚动）
- 制冷段状态：室内温度冷却模式（C7 cooling_setpoint_c）、溴化锂机组调度
- B1 状态注入语义（t_indoor_init）在制冷段继续

## 3. 测试

- `tests/test_operation.py`：制冷段运行 LP 可行（wuhan 微型 + 制冷需求）；供热段行为不变
- `tests/test_investment.py`：溴化锂容量决策（制冷峰值 → 容量）；无制冷需求场景零变化
- `tests/test_constraints/`：制冷段 C2 平衡、C7 冷却模式、溴化锂耦合
- `tests/test_mpc.py`：制冷段闭环（冷却模式）
- 场景级：wuhan-001（cooling_demand=true）→ 投资 LP + 运行 LP 全季 optimal + MPC 闭环
- COP 敏感性：COP ∈ {0.7, 1.0, 1.3} 投资容量变化（答辩素材）

## 4. 版本与文档

- 版本 0.1.39（或独立批次）
- `docs/demo/b3-summer-periods.md`：层 2 完成注记（制冷模型接入——冷热联供闭环）
- `docs/demo/s8-three-scenario-coverage.md`：wuhan/chengdu 冷热联供口径更新
- 答辩叙事：南方新建场景冷热联供（夏热冬冷）——从需求到容量到运行的全链路

## 5. 验收标准

1. wuhan-001（cooling_demand=true）：投资 LP + 运行 LP 全季（供暖年）optimal
2. 溴化锂容量正（制冷需求驱动）；无制冷需求场景零变化
3. MPC 闭环制冷段运行（冷却模式）
4. COP 敏感性结论（答辩素材）
5. 全量回归 + 版本一致

### 5.1 验收状态（2026-08-10 回填）

1. ✅ wuhan-001：投资 LP + 运行 LP 全季（供暖年）optimal——op 全季 objective
   **3.43 亿**（SLURM job 3733，C7 季节感知修复后重跑；旧 4.96 亿含夏季错误舒适带）。
2. ✅ 溴化锂容量正（制冷需求驱动，0.1.41）；无制冷需求场景零变化（回归钉死）。
3. ⚠️ **MPC 闭环制冷段（冷却模式）：LP 侧完成、168h 全闭环阻塞**——制冷门控 mask
   切片传播 / 容量注入 / C7 季节感知舒适带（op+MPC 共享工厂）已落地，集成测试钉死
   （tests/test_mpc_cooling.py，commit fce2c2a 起；48h 冷却窗口 step-0 溴化锂
   68.2 MW 被调度）。168h 峰值制冷周闭环**阻塞**：thermasim 无制冷楼宇物理（溴化锂
   出力被当供热注入 → 室温越界 → 闭环 LP 非 optimal），scripts/mpc_cooling_verify.py
   三态语义 + 诊断 JSON 就绪，后续任务（sim 制冷物理）落地后重跑（见
   2026-08-10-mpc-cooling-window-design.md §实测结果）。
4. 未做——COP 敏感性（答辩素材）留待后续。
5. ✅ 全量回归 + 版本一致（0.1.42）。

## 6. 已知边界（本 spec 不含）

- 电力调峰耦合（"以电定热"spec 独立）
- 冷水管网/二次侧制冷输配（本 spec 一次网 + 溴化锂机组）
- 制冷碳排放口径（溴化锂驱动热源排放——需明确归因，答辩注记）
- 投资典型日扩展的具体 K/M 选择（实现时按 profiling 预算定）
