# 需求侧共用符号与常数

> 适用文档：A1 (1R1C 建筑模型)、A2 (建筑原型参数)、F1 (气象数据模型)，以及所有涉及建筑热负荷的推导。

## 符号表

| 符号 | 含义 | 单位 |
|------|------|------|
| $T_{\mathrm{out}}$ | 室外空气温度 | °C |
| $T_{\mathrm{in}}$ | 室内空气温度 | °C |
| $T_{\mathrm{in,sp}}$ | 室内设定温度，默认 20°C | °C |
| $U_{\mathrm{wall}}$ | 围护结构面积加权平均传热系数 | W/(m²·K) |
| $A_{\mathrm{env}}$ | 围护结构外表面积 | m² |
| $V$ | 供暖建筑体积 | m³ |
| $\mathrm{ACH}$ | 综合换气次数（渗透 + 机械通风） | 1/h |
| $\tau$ | 建筑时间常数 $\tau = C_m / (U_{\mathrm{wall}} A_{\mathrm{env}} + \rho c_p \cdot \mathrm{ACH} \cdot V/3600)$ | h |
| $\mathrm{SHGC}$ | 窗太阳得热系数 | — |
| $\mathrm{WWR}$ | 窗墙比（窗面积 / 围护面积） | — |
| $I_{\mathrm{solar}}$ | 水平面/垂直面太阳辐照度 | W/m² |
| $q_{\mathrm{int}}$ | 内部得热密度（人员 + 照明 + 设备） | W/m² |
| $Q_{\mathrm{trans}}$ | 围护结构传导热损失 | kW |
| $Q_{\mathrm{vent}}$ | 通风/渗透热损失 | kW |
| $Q_{\mathrm{solar}}$ | 太阳辐射得热 | kW |
| $Q_{\mathrm{int}}$ | 内部得热 | kW |
| $Q_{\mathrm{supply}}$ | 供暖系统供热量 | kW |

## 常数表

| 常数 | 值 | 来源 |
|------|-----|------|
| $\rho_{\mathrm{air}}$ | 1.20 kg/m³（~20°C） | `building.py:23` |
| $c_{p,\mathrm{air}}$ | 1.005 kJ/(kg·K) | `building.py:24` |
| $\rho c_{p,\mathrm{air}}$ | 1.206 kJ/(m³·K) | `building.py:25` |
| 太阳常数 | 1367 W/m² | — |
| $T_{\mathrm{ground}}$（北方） | ~10°C（年均） | 严寒/寒冷地区 1.5m 埋深 |
| $T_{\mathrm{ground}}$（南方） | ~18°C（年均） | 夏热冬冷地区 1.5m 埋深 |

## 六类建筑原型参数表

来源：`thermanexus/physics/building.py` ARCHETYPES 字典（lines 357-384）

| 原型 | $U_{\mathrm{wall}}$ | ACH | SHGC | WWR | $q_{\mathrm{int}}$ (W/m²) | $C_m$ (kJ/m²K) |
|------|---------------------|-----|------|-----|--------------------------|----------------|
| residential_heavy | 1.0 | 0.3 | 0.6 | 0.2 | 3.0 | 300 |
| residential_light | 0.8 | 0.5 | 0.5 | 0.3 | 4.0 | 80 |
| commercial | 0.6 | 1.0 | 0.4 | 0.4 | 15.0 | 150 |
| industrial | 0.5 | 2.0 | 0.3 | 0.1 | 30.0 | 100 |
| southern_residential | 0.6 | 0.4 | 0.45 | 0.35 | 5.0 | 120 |
| southern_commercial | 0.5 | 0.8 | 0.35 | 0.45 | 20.0 | 100 |

## 标准/文献索引

| 标准 | 适用范围 |
|------|---------|
| ISO 13790:2008 | 建筑能耗简化小时法（1R1C 模型基础） |
| GB 55015-2021 | 建筑节能与可再生能源利用通用规范 |
| GB 50189-2015 | 公共建筑节能设计标准 |
| GB 50736-2012 | 民用建筑供暖通风与空气调节设计规范 |
| JGJ 134-2010 | 夏热冬冷地区居住建筑节能设计标准 |
