# 处理后的数据库

| 文件 | 源 | 构建脚本 | 说明 |
|---|---|---|---|
| `buildingdata-xauat.db` | `data/raw/buildingdata-xauat/`（1045 站 JSON） | `scripts/build-db-xauat.py` | 建筑节能设计基础数据共享平台（西建大），~17 MB |
| `statistical-data-cnki.db` | `data/raw/statistical-data-cnki/`（105 个年度指标 CSV） | `scripts/build-db-cnki.py` | CNKI 国家统计局数据库（szjk.cnki.net），~10 MB |

## osm/（OSM 城市 PBF 切片）

composer 预处理产出的 7 城市 OSM PBF 文件（从 `data/external/planet-260706.osm.pbf` 裁剪），供 `osm_reader` 离线读取路网与建筑：`chengdu/jinan/jiuquan/shenyang/wuhai/wuhan/xian.osm.pbf`。

---

# 建筑节能设计基础数据共享平台 — SQLite DB

> 源平台: 西安建筑科技大学 [buildingdata.xauat.edu.cn](https://buildingdata.xauat.edu.cn/)

##  Schema

### `stations`（1045 行，每行 = 一站）

| 列 | 类型 | 说明 |
|---|---|---|
| station_id | INTEGER PK | 站号（如 57083） |
| city | TEXT | 城市名（如 郑州） |
| province | TEXT | 省份 |
| longitude / latitude | REAL | 经纬度 |
| altitude_m | REAL | 海拔（米） |
| climate_zone | TEXT | 气候区（GB 50736，如 2 = 寒冷地区） |
| monthly_json | TEXT | 温/湿/辐射月均值（12 月） |
| wind_json | TEXT | 16 风向 × 8 风速级频率 |
| typical_year_json | TEXT | 设计典型气象年（288h × 7 参数），32 站为 NULL |
| outdoor_json | TEXT | 42 项不保证率室外设计参数 |

### `missing_endpoints`（32 行）

列出 `typical_year` 缺失的站点（其余 6 个端点正常）。

## 使用方式

### 1. 按城市找站号

```python
import sqlite3
conn = sqlite3.connect("data/processed/buildingdata-xauat.db")
sid = conn.execute(
    "SELECT station_id FROM stations WHERE city = ?", ("郑州",)
).fetchone()[0]
```

### 2. 读一站全部数据（composer典型用法）

```python
import json
row = conn.execute(
    "SELECT monthly_json, wind_json, typical_year_json, outdoor_json "
    "FROM stations WHERE station_id = ?", (sid,)
).fetchone()
climate = json.loads(row[0])          # temperature / humidity / solar
wind    = json.loads(row[1])
ty      = json.loads(row[2]) if row[2] else None
outdoor = json.loads(row[3])
```

### 3. 取具体字段

```python
# 月均温（12 月）
temp_avg = climate["temperature"]["dayAvgMonthAvgList"]   # list[float], len 12

# 冬季供暖室外计算温度（48h 不保证）
t_heat = outdoor["ocpMulgrpcInfo"]["temperWinAirCt48Hours"]   # °C

# 典型年 288h 干球温度（12 典型日 × 24h）
dry_tem = ty["typicalYear"]["result"][0]["dryTem"]   # list[float], len 288
```

### 4. 按省份 / 气候区筛站

```python
# 河南省全部站
henan = conn.execute(
    "SELECT station_id, city FROM stations WHERE province = '河南'"
).fetchall()

# 严寒地区（气候区 1）全部站
severe = conn.execute(
    "SELECT station_id, city FROM stations WHERE climate_zone = '1'"
).fetchall()
```

## 对接 ThermaNexus composer

| 用途 | 字段路径 |
|---|---|
| 供暖室外计算温度 | `outdoor.ocpMulgrpcInfo.temperWinAirCt48Hours` |
| 冬季空调室外计算温度 | `outdoor.ocpMulgrpcInfo.temperWinAirCt24Hours` |
| 夏季空调（干/湿球，1/5/10 天不保证） | `outdoor.ocpMulgrpcInfo.temperSumAirCdat*Days*Dry/Wet` |
| 月均温 → 度日数 | `temperature.dayAvgMonthAvgList` |
| 月总辐射 → 光伏/集热 | `solar.daySumList` |
| 典型年 → Investment LP 典型日 | `typicalYear.result[*].dryTem/sunRad/...` |

## 注意

- `typical_year` 是**设计典型气象年**（GB 50736 格式：12 个代表日 × 24h = 288 值），**不是** 8760h 全年时序。适合 typical-day clustering，不适合 Operation LP 全年模拟。
- 32 站 `typical_year_json` 为 NULL（服务端数据缺失），使用前判空。
- 城镇级建模时，composer需自行建立"城镇 → 最近站"映射（可用 `longitude/latitude` 做距离计算，或直接用 `city` 名匹配）。

---

# CNKI 国家统计局统计数据库 — SQLite DB

> 来源: CNKI 中国经济社会大数据研究平台（szjk.cnki.net），2026-07 采集
> 字段选用: `ref/survey/cnki-database/COMPOSER-FIELDS-TO-USE.md`
> 构建脚本: `scripts/build-db-cnki.py`
> 重构建命令: `uv run python scripts/build-db-cnki.py`
> 校验命令: `uv run python scripts/build-db-cnki.py --verify`

composer 是 ThermaNexus 唯一的外部统计数据库消费方；本 DB 是 `data/raw/statistical-data-cnki/` 的规范化形态，供 composer 离线查阅。

## 文件清单

- 105 个源 CSV 文件，`NN_指标名_单位.csv`（`NN` = 01–05 数据库代号）
- 105 个指标、378 个地域、175,101 行观测值（其中 151,510 行非空）

## Schema

```
databases(id TEXT PK, name, dimension_id, frequency)
indicators(id INTEGER PK, db_id FK, name, unit, priority,
           n_years, n_regions, first_year, last_year,
           UNIQUE(db_id, name, unit))
regions(id INTEGER PK, name UNIQUE, level)      -- level ∈ {国家, 省, 市}
obs_values(indicator_id FK, region_id FK, year, value,
           PK(indicator_id, region_id, year))
```

- `priority` 直接来自 `ref/survey/cnki-database/COMPOSER-FIELDS-TO-USE.md`：**P0** 必需输入、**P1** 校准用、**P2** 冗余校验、**R** 参考信息。约 8 个指标因采集字段与选用表略有出入而未匹配，`IS NULL`。
- `regions.level` 仅按名称启发式推断（国家 = `中国`；省 = 31 个省级行政区；其余为**市**）。02 县城库的"地域"列实际是**省**（汇总到省级），composer 使用时请按 `level` 列区分，不可将 02 的地区当市级 zone 对待。
- CSV 原始列头 `指标名称(单位)` 是模板占位，真实指标名取自每文件首行数据单元（每行重复相同指标名）。
- `obs_values.value` 空值存储为 `NULL`（代表原始 CSV 的缺失单元格）。

### 便捷视图

| 视图 | 说明 |
|---|---|
| `v_values` | 全连接视图：`db_id, db_name, indicator_id, indicator, unit, priority, region_id, region, region_level, year, value` — 单表查询即可，无需 JOIN。 |
| `v_coverage` | 每个指标一行：`id, db_id, name, unit, priority, n_regions, n_years, first_year, last_year` — 用于查看覆盖度。 |

## 数据概览

| 数据库 | 中文名 | 指标数 | 地域数 | 年份跨度 | 主要维度 |
|---|---|---|---|---|---|
| 01 | 中国城市统计 | 50 | 348 | 1999–2024 (26) | 集中供热 / 用地 / 人口 / 用气 / 投资 |
| 02 | 中国县城统计 | 12 | 30 | 2006–2023 (18) | 县城人口 / 用地 / 供热投资（省级汇总） |
| 03 | 中国能源统计 | 14 | 32 | 2003–2023 (21) | 加工转换效率 / 天然气 / 行业能耗 |
| 04 | 中国城乡建设统计 | 26 | 32 | 1985–2024 (40) | 用地细分（10 类）/ 市政投资 / 维护 |
| 05 | 中国人口普查 | 3 | 367 | 2000–2020 (3) | 总人口 / 城镇人口 / 非农业户口比重（普查年） |

### 优先级分布

| priority | 数量 | 说明 |
|---|---|---|
| P0 | 24 | 直接进入 ScenarioModel |
| P1 | 25 | 间接推算 / 校准用 |
| P2 | 12 | 冗余校验（交叉验证） |
| R | 36 | 参考信息 |
| NULL | 8 | 采集的附加字段（未列入选用表，保留） |

## 使用方式

### 1. 全表查询（通过视图）

```python
import sqlite3
conn = sqlite3.connect("data/processed/statistical-data-cnki.db")

# 某市某指标时间序列
rows = conn.execute("""
    SELECT year, value FROM v_values
     WHERE indicator = '城市集中供热面积' AND region = '郑州市'
     ORDER BY year DESC
""").fetchall()

# 跨库交叉校验：01 vs 04 的建成区面积
rows = conn.execute("""
    SELECT db_id, year, value FROM v_values
     WHERE indicator = '城市建成区面积' AND region = '郑州市'
     ORDER BY db_id, year DESC
""").fetchall()
```

### 2. 按 composer 优先级筛选输入字段

```python
p0 = conn.execute("""
    SELECT db_id, name, unit, n_regions, first_year, last_year
      FROM v_coverage
     WHERE priority = 'P0'
     ORDER BY db_id, name
""").fetchall()
```

### 3. 查特定城市全部可用指标

```python
indicators = conn.execute("""
    SELECT DISTINCT indicator, unit, db_id FROM v_values
     WHERE region = '郑州市' AND year = 2023
     ORDER BY db_id, indicator
""").fetchall()
```

### 4. CSV 导出（便于 composer 调试）

```python
import pandas as pd
df = pd.read_sql_query("""
    SELECT region, year, value FROM v_values
     WHERE indicator = '城市集中供热面积'
""", conn)
pivot = df.pivot(index="region", columns="year", values="value")
pivot.to_csv("heating_area.csv")
```

## 口径与已知限制

- 01 城市库的"城区 / 市区 / 市辖区"是**三套不同口径**，composer 只能采其一。默认按 COMPOSER-FIELDS-TO-USE.md 选用表，集中供热能力/面积/管网长度取全市口径。
- 02 县城库地域是**省级**汇总，不是县城本身。需用 `level = '省'` 过滤，不可直接当城市 zone。
- 05 人口普查是**普查年**粒度（2000 / 2010 / 2020），不能与 01/04 的连续年度值直接对齐；仅作校验。
- 同指标跨库并存（如 01 与 04 都有"城市建成区面积"）是**设计如此**——01 口径与 04 口径不同，composer 按选用表优先级采信。
- 单位换算责任在 composer：03 能源库的单位混合（万吨标准煤 / % / 万立方米），使用前请核对 `unit` 列。
- 数值精度为原始浮点，部分单元格以 `.0` 结尾（如 `689611.0` 人）— CNKI 接口导出格式，非舍入误差。
