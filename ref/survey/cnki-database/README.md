# CNKI 国家统计局数据库 字段清单

> 来源：CNKI 中国经济社会大数据研究平台（szjk.cnki.net）
> 采集时间：2026-07-12
> API：`POST /numerical-db-building/select/getProjectLibIndexTreeForArea`
> 请求参数：`{areaCodes: [], dimensionId: "...", timeFrequency: "year"|"month"}`

## 文件索引

| 文件 | 数据库 | dimensionId | 频率 | 指标量 | 与供热课题相关性 |
|------|--------|------------|------|--------|----------------|
| [01-china-city-statistics.md](01-china-city-statistics.md) | 中国城市统计数据库 | `595b3bf46c0b44469ae0d38f531cd789` | 年度 | 880 | ★★★ 城市集中供热（21项）在"城市建设"下 |
| [02-china-county-statistics.md](02-china-county-statistics.md) | 中国县城统计数据库 | `b15573b2930f4154a299e6399926e6ea` | 年度 | 314 | ★★★ 县城集中供热（20项）在"县城建设"下 |
| [03-china-energy-statistics.md](03-china-energy-statistics.md) | 中国能源统计数据库 | `23f44ef9841e4806868e21b6189400c5` | 年度 | 4870 | ★★★ 能源消费（3044项）+能源平衡表（973项） |
| [04-china-urban-rural-construction.md](04-china-urban-rural-construction.md) | 中国城乡建设统计数据库 | `fd70bbdbd51843a39a952f19a2782b9d` | 年度 | 1386 | ★★ 城市/县城/村镇供热全覆盖 |
| [05-china-population-census.md](05-china-population-census.md) | 中国人口普查数据库 | `4d1fbde3979a4b218f0b1693773d795d` | 普查年度 | 223 | ★ 人口结构辅助分析 |
| [06-china-city-monthly.md](06-china-city-monthly.md) | 城市统计数据库（月度） | `e753e340d53e414687f9f04eabd79b7d` | 月度 | 21975 | ★ 能源月度消费（1230项） |

## 使用方式

1. 在对应数据库页面登录机构账号（需校园网/VPN）
2. 浏览器开发者工具 → Network → 找到 `getProjectLibIndexTreeForArea` 请求
3. 请求体中 `dimensionId` 即上表所示，`timeFrequency` 为 `year` 或 `month`
4. 响应 `result[]` 为一级分类数组，每个分类含 `children[]` 子分类，叶子节点为最终指标

## 备注

- 部分维度指标量较大（月季度 21975 项），按需调用，避免一次性请求导致超时
- 叶子节点含 `name`（指标名）、`unit`（计量单位）、`id`（指标 ID，可用于后续数据检索）
- 所有数据库通过同一 API 路径 + 不同 `dimensionId` 区分，`areaCodes: []` 表示全国
