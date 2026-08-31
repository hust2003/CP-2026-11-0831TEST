# 储能共用符号与常数

> 适用文档：D1 (储热能量平衡)、D2 (热化学储热)，以及所有涉及储热建模的推导。

## 符号表

| 符号 | 含义 | 单位 |
|------|------|------|
| $\mathrm{SOC}$ | 储能状态（$E/E_{\max}$） | — |
| $V_{\mathrm{hot}}$ | 热层体积 | m³ |
| $V_{\mathrm{cold}}$ | 冷层体积 | m³ |
| $T_{\mathrm{hot}}$ | 热层温度 | °C |
| $T_{\mathrm{cold}}$ | 冷层温度 | °C |
| $\sigma$ | 自放热率（self-discharge） | %/h 或 1/h |
| $\eta_{\mathrm{RTE}}$ | 往返效率，分解为 $\eta_{\mathrm{RTE}} = \eta_{\mathrm{chg}} \cdot \eta_{\mathrm{sto}} \cdot \eta_{\mathrm{dis}}$ | — |
| $C_{\mathrm{rate}}$ | 充放倍率（1 h 内可充放容量占比） | 1/h |

## 四种储热技术参数

来源：CLAUDE.md 技术目录 (§Technology Catalog)

| 类型 | RTE | $\sigma$ [%/h] | $C_{\mathrm{rate}}$ [1/h] | $T_{\mathrm{hot,max}}$ [°C] | 中国部署案例 |
|------|-----|----------------|--------------------------|----------------------------|-------------|
| TTES（常压水箱） | 0.88 | 0.20 | 0.30 | 98 | SPIC 累计 ~100,000 m³ |
| PTES（坑式储热） | 0.62–0.75 | 0.03–0.05 | 0.15 | 90 | 济南唐冶 81,000 m³ (2024) |
| BTES（钻孔储热） | ~0.70 | 0.02–0.03 | 0.08 | 80 | 赤峰 468 钻孔 (2016，世界最大高温 BTES) |
| ATES（含水层储热） | 0.60–0.80 | 0.03–0.05 | 0.20 | 80 | 上海鲜花港 (2015) |
| 热化学储热 | 0.75 | ~0.01 | 0.10 | 150（充热阈值） | — |

## 水热物性表（50–110°C，间隔 20°C）

| $T$ [°C] | $\rho$ [kg/m³] | $c_p$ [kJ/(kg·K)] | $\rho c_p$ [MJ/(m³·K)] |
|-----------|----------------|-------------------|------------------------|
| 50 | 988.0 | 4.181 | 4.13 |
| 70 | 977.8 | 4.190 | 4.10 |
| 90 | 965.3 | 4.208 | 4.06 |
| 110 | 951.0 | 4.233 | 4.02 |

> 注：`piecewise.py` TwoNodeStorage 取 $\rho c_p = 4.18$ MJ/(m³·K) 作为工程近似值——在 50–110°C 范围内误差 <4%。

## 双节点分层模型

来源：`piecewise.py` TwoNodeStorage (lines 241–279)

$$V_{\mathrm{hot}} + V_{\mathrm{cold}} = V_{\mathrm{total}} \quad \text{(体积守恒)}$$
$$T_{\mathrm{hot}} \ge T_{\mathrm{cold}} \quad \text{(热分层约束)}$$
$$E = \rho c_p (V_{\mathrm{hot}} T_{\mathrm{hot}} + V_{\mathrm{cold}} T_{\mathrm{cold}}) \quad \text{(总储能)}$$
