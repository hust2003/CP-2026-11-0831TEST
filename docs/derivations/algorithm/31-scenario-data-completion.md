# 31 — 三大场景数据完善（重做）

> **状态**: 完成 · **日期**: 2026-08-18 · **任务**: D2 三大场景数据完善（重做）

## 1. 任务目标

基于审计报告 [24-scenario-data-audit](24-scenario-data-audit.md)，完善三个赛题虚拟场景数据：

1. 确认并修正 `city_type` 字段（south→`southern_new`，smallcity→`northern_small`）
2. 确认 thermasim 桥接文件存在
3. 输出数据完善报告

## 2. 审计发现回顾

审计报告核心发现：

| # | 审计项 | 审计时状态 | 本任务处理 |
|---|---|---|---|
| M1 | city_type 全为 `northern_large`（默认值） | ❌ 需修正 | ✅ 已修正（审计后已修复） |
| M2 | building_stats 缺 DHW/人数/ACH/内热 | ⚠️ 低 | ⏸️ 标记为后续任务（>2h，不阻塞） |
| M3 | thermasim 桥接文件缺失 | ❌ 需生成 | ✅ 已存在（审计误报） |
| M4 | heating_curve=None | ⚠️ 低 | ⏸️ 保持默认 75/45°C |

## 3. city_type 检查结果

`city_type` 为 scenario.json 根级字段，`contracts/scenario.py` `CityType` 三枚举：`northern_large` / `northern_small` / `southern_new`。

| 场景 | 期望 city_type | 实际 city_type | 状态 |
|---|---|---|---|
| `virtual-north-001` | `northern_large` | `northern_large` | ✅ 正确，无需修改 |
| `virtual-smallcity-001` | `northern_small` | `northern_small` | ✅ 正确（审计后已修复） |
| `virtual-south-001` | `southern_new` | `southern_new` | ✅ 正确（审计后已修复） |

**结论**：三场景 `city_type` 均已正确。`virtual-smallcity-001` 与 `virtual-south-001` 的 scenario.json 修改时间为 2026-08-17 23:26（审计完成后修复），本任务确认无需额外修改。

> **影响说明**：C15 城市场景约束（`_city_mode.py`）按 `city_type` 分支（northern_large 分布式≤30%、northern_small 热泵≥50%、southern_new 无约束）。当前 `INVESTMENT_CONSTRAINTS` 未包含 `city_mode`，C15 不参与 LP 构建，故 `city_type` 默认值不影响求解结果；后续启用 C15 前保持字段正确即可。

## 4. thermasim 桥接文件状态

桥接文件位于 `data/derived/<scenario>/{sources,pipes,storage}.json`，由 `forge/derived_writer.py` 生成。

| 场景 | sources.json | pipes.json | storage.json | 状态 |
|---|---|---|---|---|
| `virtual-north-001` | ✅ 25 条（含 capacity_MW / technology / fuel_type 等 9 字段） | ✅ 7 条（含 length_m / diameter_mm / roughness_mm） | ✅ 0 条（无蓄热，符合预期） | ✅ 完整 |
| `virtual-smallcity-001` | ✅ 7 条 | ✅ 3 条 | ✅ 0 条 | ✅ 完整 |
| `virtual-south-001` | ✅ 8 条 | ✅ 6 条 | ✅ 0 条 | ✅ 完整 |

**结论**：三场景桥接文件均已存在且数据有效。审计报告 M3 为误报（审计时基于主 checkout 实测，桥接文件实际已生成）。`storage.json` 为空列表是正确的——虚拟场景 spec 未配置蓄热，thermasim 仿真时 storage 列表为空即表示无蓄热设备。

### 4.1 桥接字段验证

**sources.json** 字段：`source_id`, `node`, `technology`, `capacity_MW`, `cop_or_efficiency`, `ramp_rate_pct_per_h`, `min_load_pct`, `fuel_type`, `emission_factor_tCO2_per_MWh`

**pipes.json** 字段：`pipe_id`, `from_node`, `to_node`, `length_m`, `diameter_mm`, `roughness_mm`

字段与 `thermasim/simulation/` 消费接口一致，无缺失。

## 5. 未处理项（标记为后续任务）

| # | 项目 | 原因 | 建议 |
|---|---|---|---|
| — | M2 building_stats 补全（DHW/人数/ACH/内热） | 需 building_factory Step 6 重算 small 基座，工作量 >2h，阻塞本任务 | 后续单独任务处理；LP 当前不消费，无实际影响 |
| — | M4 heating_curve 气候差异化注入 | 当前回退默认 75/45°C，对 LP 可行性无影响 | 若需气候区分供温曲线，按气候区注入参数 |

## 6. 结论

- **三场景 `city_type` 全部正确**（north=`northern_large`、smallcity=`northern_small`、south=`southern_new`），无需修改。
- **三场景 thermasim 桥接文件全部存在**且字段完整（sources/pipes/storage.json），M3 审计误报确认。
- **本任务零代码修改**，仅输出确认报告。
- 数据完善度支撑实验组 P0-P2 全部实验（spec 2026-08-16 §5 批次 1-4）。
