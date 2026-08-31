# External source data (downloaded, never modified)

原始外部数据源——下载后不再修改，供 composer 消费时只读引用。
本目录内容均为 GB/TB 级原始数据，已加入 `.gitignore`，仅本 README 纳入版本控制。

## 目录结构

```
data/external/
├── gba/                          # 全球建筑足迹（GeoJSON，按经纬度网格分片）
│   ├── LoD1/                     # LoD1 级别（建筑轮廓 + ML 推断高度）
│   │   ├── asiaeast/             # 东亚分区（中国东部）
│   │   └── asiawest/             # 西亚/中亚分区
│   └── Polygon/                  # 多边形版本（EPSG:3857）
│       ├── asiaeast/
│       └── asiawest/
├── cmab/                         # CMAB 中国建筑图谱（Zhang et al. 2025 ScientificData）
│   ├── provinces/                # 31 个省级 zip（footprint + 高度）
│   ├── docs/                     # README、metadata.csv、论文 PDF
│   ├── code/                     # 配套代码（.rar）
│   └── model/                    # 训练好的模型（.rar）
├── planet-260706.osm.pbf         # OSM 行星级 PBF 切片（城市范围裁剪源）
├── China_1.rar                   # 建筑数据分卷（zenodo 12674244）
├── hubei.zip                     # 湖北省建筑数据（figshare）
├── raw/                          # 原始 GIS 数据（太阳能、风资源）
│   ├── China_GISdata_LTAym_AvgDailyTotals_GlobalSolarAtlas-v2_GEOTIFF.zip
│   ├── China_GISdata_LTAym_YearlyMonthlyTotals_GlobalSolarAtlas-v2_GEOTIFF.zip
│   ├── GSA_Global-PV-potential-study_Factsheet_China.pdf
│   └── GWA_CHN_power-density_10m.tif
├── station_coords.json           # 气象站坐标
└── techno_economic.json          # 技术经济参数
```

## 数据来源

| 来源 | 说明 | 消费者 |
|------|------|--------|
| GBA（GlobalBuildingAtlas） | 建筑轮廓 LoD1/Polygon + ML 推断高度，覆盖 55 城 | composer（gba_reader） |
| CMAB（China Building Atlas） | Zhang et al. 2025，31 省建筑 footprint + 高度，比 GBA 更准 | composer（待集成） |
| OSM（OpenStreetMap） | 路网、建筑、用地性质 | composer（osm_reader） |
| Global Solar Atlas（世界银行） | 中国年均/日均辐照度 GeoTIFF | composer（weather_mapper） |
| Global Wind Atlas | 中国 10m 风功率密度 | composer（weather_mapper） |

## 下载来源

| 数据 | 来源 URL |
|------|----------|
| GBA | https://github.com/globalbuildingatlas |
| CMAB | https://zenodo.org/records/11397015 |
| China_1.rar | https://zenodo.org/records/12674244 |
| hubei.zip | https://figshare.com/ndownloader/files/53699510 |
| OSM PBF | https://planet.openstreetmap.org/ |
| Global Solar Atlas | https://globalsolaratlas.info/ |
| Global Wind Atlas | https://globalwindatlas.info/ |

## 下载脚本

- `scripts/download_gba.py` — 下载 GBA 建筑足迹
- `scripts/extract_cities.py` — 从 OSM PBF 裁剪城市范围

## 注意

- 本目录除 README.md 外均已加入 `.gitignore`，请勿手动修改数据文件。
- 精确的消费字段清单见 `ref/survey/cnki-database/COMPOSER-FIELDS-TO-USE.md`（统计字段）与各脚本内联注释。
