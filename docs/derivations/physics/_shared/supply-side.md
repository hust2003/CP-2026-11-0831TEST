# 供给侧共用符号与常数

> 适用文档：B1 (热泵 COP)、B2 (CHP 可行域)、B3 (太阳能集热器)、B4 (燃烧型热源)、B5 (余热+电锅炉)，以及所有涉及热源建模的推导。

## 符号表

| 符号 | 含义 | 单位 |
|------|------|------|
| $\mathrm{COP}$ | 性能系数（实际） | — |
| $\mathrm{COP}_{\mathrm{Carnot}}$ | 逆卡诺循环 COP $= T_h/(T_h - T_c)$ | — |
| $\mathrm{COP}_{\mathrm{Lorenz}}$ | Lorenz 循环 COP（变温热源） | — |
| $\eta_{\mathrm{II}}$ | 第二定律效率 $\eta_{\mathrm{II}} = \mathrm{COP}/\mathrm{COP}_{\mathrm{Carnot}}$ | — |
| $T_{\mathrm{supply}}$ | 热源供水温度 | °C |
| $T_{\mathrm{return}}$ | 热源回水温度 | °C |
| $T_{\mathrm{ambient}}$ | 环境温度（空气源/地表水源） | °C |
| $P_e$ | 电力消耗功率 | MW |
| $P_h$ | 热出力 | MW |
| $\eta_{\mathrm{boiler}}$ | 锅炉热效率 | — |
| $\mathrm{LHV}$ | 燃料低位发热量 | MJ/kg 或 MJ/Nm³ |
| $\mathrm{EF}$ | 碳排放因子 | tCO₂/MWh |

## 常数表

| 常数 | 值 | 来源 |
|------|-----|------|
| 天然气 LHV | ~35.9 MJ/Nm³ | 工程常用值 |
| 天然气 EF | ~0.202 tCO₂/MWh | 中国区域电网基准线排放因子 |
| 燃煤 LHV | ~20.9 MJ/kg | GB/T 213 |
| 燃煤 EF | ~0.341 tCO₂/MWh | 中国区域电网基准线排放因子 |
| 生物质 LHV（30% 含水率） | ~15 MJ/kg | IEA Bioenergy |
| 生物质 EF (biogenic) | 0（不计入 Scope 1） | IPCC 2006 Guidelines |
| 电网碳排放因子 | 0.5306 tCO₂/MWh | CABR 平台默认值 (`mteng_params.json`) |

## 热源温度品位分级

| 品位 | 温度区间 | 对应热源 |
|------|---------|---------|
| 高品位 ($>100$°C) | 100–250°C | 燃煤 CHP（背压机 110–130°C，抽凝机可达 250°C）、生物质锅炉 (110–130°C) |
| 中品位 ($45$–$100$°C) | 45–100°C | 燃气锅炉、空气源热泵 (≤65°C)、水源热泵 (≤85°C) |
| 低品位 ($<45$°C) | 15–45°C | 太阳能集热 (35–80°C)、工业余热 (30–90°C)、电锅炉（可匹配任意供温） |

## 关键文献

| 引用 | 用途 |
|------|------|
| Staffell et al. (2012), *Energy Environ. Sci.* | 热泵 COP 性能曲线经验公式 |
| Verhelst et al. (2012), *Energy and Buildings* 45, 43–53 | 空气源热泵 COP-$T_{\mathrm{ambient}}$ 相关性量化 |
| Beiron et al. (2023), *Int. J. Greenhouse Gas Control* 129, 103973 | CHP 与碳捕集集成热电可行域 |
