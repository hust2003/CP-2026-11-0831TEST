# S6 Spec — 跨季节储热：投资层容量决策

> 日期: 2026-08-05 | 总设计: 2026-08-05-network-restructure-design.md 批次 C | 依赖: A 批稳定后（optimization 同层改动）

## 1. 目标

赛题场景一（北方大城市改造）明确点名"**跨季节储热**"（工业余热夏季充储、冬季放热的
存量替代与调峰解耦叙事）。现状储热容量是场景静态配置、无投资层容量决策——
S6 将储热容量决策入投资 LP。

## 2. 事实基础（2026-08-05 实证）

- 运行变量：x_charge/x_discharge/x_soc 在 _base_model.py:613-620（共享变量，投资/运行 LP 均有）
- **C13 seasonal_storage 已有跨典型日递推**（_seasonal_storage.py：日 k 末 SOC → 日 k+1 首
  SOC，weight_k·24h 自放热衰减，hasattr(cluster_weights) 激活）——"季节尺度表达"机制已存在
- **⚠️ 循环闭合缺失（v2 实证修正，P1）**：C13 只建 k→k+1 链接（range(n_weights−1)），
  **无循环闭合代码**（末典型日末 SOC → 首典型日初 SOC 无链接；首典型日初 SOC 无初值钉扎；
  且优化层无 c_rate 限功率约束——可一小时放空整池）。**当前投资 LP 已存在"免费午餐"
  漏洞**：x_soc[t0] 可免费置满并从 t0 免费放热，对冲本应购燃料的热量（按 zone × 2000 MWh
  免费能量）；S6 引入 x_new_storage 后 LP 会为免费午餐"建储"。原 spec 的"循环边界"表述
  **失实**——优化/CLAUDE.md 同样失实，一并修正
- 场景配置：technologies.storage = [water_tank, pit_storage]（pit_storage = 跨季节坑式，
  已启用）；storage_params 在 data/resources/techno_economic.json（含造价）
- 缺口确认（v2 修正）：投资/运行 LP 均有共享 x_soc（_base_model.py:614-616），但**容量为
  静态 Param**（绑 techno_economic capacity_MWh 500/2000，_base_model.py:525/535），
  **无容量决策变量**——投资层无法在"建储热 vs 建源 vs 建管"间权衡

## 3. 规格

### 3.1 投资层储热容量变量

```
新变量：x_new_storage(s,z) ∈ ℝ+   储热技术 s ∈ S_storage 在 zone z 的容量 [MWh]
目标：+ Σ ann(s)·x_new_storage(s,z)
      ann(s) = capex_CNY_per_kWh × 1000 × _crf(discount_rate, lifetime_years)
      （v2 P2-1 钉死：techno_economic 字段为 CNY/kWh → MWh 需 ×1000；_crf 用
      objectives.py:108-111 现有函数，discount_rate 取 config.economic）
约束：
  · SOC 上限：x_soc[t,s,z] ≤ x_new_storage(s,z)（投资 LP 内；运行 LP 用固定容量）
  · 容量上限：x_new_storage(s,z) ≤ max_storage_capacity
      （v2 P2-2：来源 = catalogue capacity_MWh（pit 2000 MWh）——但北方大城市跨季储热
      典型需数十 GWh 级，2000 MWh 上限可能绑死叙事；场景覆盖参数化，验收报告记录
      实际上限取值与敏感性）
  · 充放功率：x_charge/x_discharge ≤ c_rate(s) × x_new_storage(s,z)（v2 P2-3：
      c_rate 从 storage_params 取（pit≈0.1 量级）；当前优化层 c_rate 零命中——补约束
      否则"调峰解耦/跨季"叙事物理失真；storage_params 无 c_rate 字段则加字段）
  · **循环闭合（v2 P1-1 实施前提）**：末典型日末 SOC → 首典型日初 SOC 衰减链接
      （或首 SOC 钉扎为 0/给定值）——二选一，**必须实施**，否则"免费午餐"漏洞使
      验收 2 失真；C13 递推激活已确认（cluster_weights 路径覆盖）
```

- 时间尺度确认：投资 LP 典型日 K 天 + C13 递推 → 跨季表达成立（日链覆盖供暖季）；
  非供暖季（充储期）是否需代表时段——评估（范围：供暖季日链 + 充储简化代表日，
  细化在实现期按数据验证；v2 注明：无循环闭合前跨季语义不成立，闭合是前置项）

### 3.2 场景一叙事验证

- xian 重生成场景启用 pit_storage + 投资层决策：LP 产出储热容量，验证"工业余热/低谷电
  充储、高峰放"的跨季调度（运行 LP 全季 3648h 连续验证 SOC 轨迹）
- 对比：有/无跨季储热的 Pareto 前沿（成本-排放），量化储热价值（答辩素材）

## 4. 验收标准

1. 投资 LP 储热容量变量 + CAPEX 目标 + SOC/充放功率/循环闭合约束（单测钉语义，
   含"免费午餐"漏洞回归测试：无闭合时 LP 必滥用，有闭合后收敛）
2. xian 投资 LP 产出有限储热容量解；运行 LP SOC 轨迹连续合理——**量化判据（v2 P2-4）**：
   SOC 触底/触顶时段占比 ≤5%、日间充放循环次数有界、首/末典型日 SOC 偏差 ≤10%
3. 有/无储热 Pareto 对比报告
4. 全量回归绿
