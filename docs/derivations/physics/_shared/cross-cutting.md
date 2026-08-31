# 跨域共用符号、常数与记法约定

> 适用文档：E1 (供暖曲线)、E2 (㶲分析基础)、G1 (碳捕集)、H1 (管段造价)，以及所有 20 份物理推导的默认记法约定。

## 符号表

| 符号 | 含义 | 单位 |
|------|------|------|
| $Ex$ | 㶲（exergy） | MW 或 MWh |
| $T_0$ | 环境参考温度 $T_0 = 273.15$ K（0°C） | K |
| $\eta_{\mathrm{ex}}$ | 㶲效率 $\eta_{\mathrm{ex}} = Ex_{\mathrm{out}} / Ex_{\mathrm{in}}$ | — |
| $\Delta Ex_{\mathrm{mix}}$ | 混合㶲损失 | MW |
| $Q_{\mathrm{regen}}$ | 碳捕集再生热负荷 | GJ/tCO₂ |
| $\eta_{\mathrm{recovery}}$ | 热回收率 | — |
| $C_{\mathrm{pipe}}$ | 管网投资成本 | 10⁴ CNY |

## Carnot 因子表（关键 DH 温度点）

| $T$ [°C] | $T$ [K] | $\eta_{\mathrm{Carnot}} = 1 - T_0/T$ |
|-----------|---------|--------------------------------------|
| 150 | 423.15 | 0.355 |
| 110 | 383.15 | 0.287 |
| 65 | 338.15 | 0.193 |
| 35 | 308.15 | 0.114 |
| 20 | 293.15 | 0.068 |

## 常数表

| 常数 | 值 | 来源 |
|------|-----|------|
| MEA 再生热 | ~3.8 GJ/tCO₂（1.06 MWh/tCO₂） | Abu-Zahra et al. (2007) *Int. J. Greenhouse Gas Control*; IEAGHG (2018) *Cost of CO₂ Capture in the Industrial Sector*, Technical Report 2018/TR03; Feron (2010) *Int. J. Greenhouse Gas Control* |
| MEA 反应焓 | ~80 kJ/mol CO₂ | Kohl & Nielsen (1997) *Gas Purification* (5th ed., Gulf Publishing) Ch.2 — 氨基甲酸盐形成焓 |
| 热回收率 | 0.64–0.67 | Beiron et al. (2023) *Int. J. Greenhouse Gas Control* 129, 103973 — 65% 贫富液交叉换热器回收 + 蒸汽冷凝液回收 |
| 管段造价分界 | 0–20 MW / 20–80 MW / 80+ MW（对应 DN300/DN600 近似） | CJJ/T 34-2022 附录造价估算表；DN-容量对应见 H1 §2.4 |
| 折现率 | 5% | CABR 平台默认 (`X=0.05`) |
| 死态温度 | $T_0 = 273.15$ K（0°C） | Bejan (2016) *Advanced Engineering Thermodynamics* (4th ed., Wiley) §1.5——冬季供暖㶲分析以室外冰点以下温度为参考时㶲值趋于 1，0°C 提供适中参考基准；供暖季平均地表温度 ~0–5°C，取 0°C 为保守下界 |

## 关键文献

| 引用 | 用途 |
|------|------|
| Beiron et al. (2023), *Int. J. Greenhouse Gas Control* 129, 103973 | CHP-碳捕集集成，65% 热回收率 |
| N'Tsoukpoe et al. (2016), *Renew. Sustain. Energy Rev.* | 热化学储热材料与充能约束 |
| 吴仲华 | 总能系统理论，"温度对口，梯级利用" |
| Linnhoff & Flower (1978), *AIChE J.* | 夹点分析与过程集成 |

## 全局记法约定

**下标体系（所有推导统一）：**
- $_i$ — 热源索引（sources）
- $_s$ — 储能类型索引（storage types）
- $_z$ — 热力分区索引（zones）
- $_t$ — 时间步索引（timestep，逐时）
- $_k$ — 典型日索引（typical days）

**单位与格式约定：**
- 温度：叙述中为 °C，热力学公式中为 K（$T_{\mathrm{K}} = T_{\mathrm{°C}} + 273.15$）
- 功率/能量：MW / MWh
- 成本：10⁴ CNY（万元）或 CNY/kWh，按上下文取用
- 方程记法：遵循 ISO 80000-1，标量斜体，单位和下标正体
- 数学模式：行内 `$...$`，独立 `$$...$$`，近似用 `≈`
