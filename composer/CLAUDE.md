# CLAUDE.md — composer/

物理世界数据预处理管线——从外部数据源（GBA、OSM、气象站、统计年鉴）生成城市建筑、道路、气象、能源价格数据。本文件是 agent 开发 composer/ 模块时的唯一上下文入口。

## 依赖规则

```
composer/ 只依赖:
  - contracts/               (physical.py: 共享 Pydantic schemas BuildingRecord/Demographics,
                             ...; schedule.py: 纯函数 parse_design_temps/quality_adjust_curve
                             等——无 Pydantic 依赖)
  - geopandas + pyogrio      (空间数据读写)
  - shapely + pyproj         (几何 + 投影)
  - scikit-learn             (KDTree 空间 join)
  - NumPy                    (数值计算)
  - sqlite3                  (CNKI / xauat 数据库读取)
  - tippecanoe + pmtiles     (矢量瓦片生成——tile.py 可选)

composer/ 禁止:
  - import thermanexus/      (任何子包——零例外)
  - import thermasim/        (任何子包——零例外)
  - import fastapi           (CLI 工具，非 Web 服务)
```

composer 是依赖图的叶子节点——仅依赖 contracts/ 和第三方库，与 thermanexus/thermasim 零交叉依赖。

## 模块清单

| 模块 | 职责 | 行数 | 状态 |
|------|------|------|------|
| `pipeline.py` | 主编排——`compose_city(city)` 10 步管线 (incl. OPTICS + Delaunay) + building_stats 聚合 + cities.json 更新 | ~980 | ✅ Phase 2 |
| `zone_partition.py` | OPTICS 空间分区 + Delaunay 候选管 + 小区合并 (cap ≤ MAX_ZONES) + substation 锚定 (`partition_with_anchors`) + 网格降采样 (`grid_downsample`) | ~560 | ✅ Phase 2 / S3 |
| `zone_diagnostics.py` | 分区质量诊断（规模分布/站归属/质心-锚点距离，2 km 界值）——纯函数，S3 §3.3 | ~230 | ✅ S3 |
| `gba_reader.py` | GBA Polygon + LoD1 高度数据加载 + bbox 裁剪 | ~270 | ✅ |
| `osm_reader.py` | OSM PBF → GeoDataFrame（建筑/道路/用地） | ~270 | ✅ |
| `building_factory.py` | 6 步建筑属性生成（Step 6 = 24 项逐栋热工/末端/时段/水力学参数，向量化）+ OSM 标签转移（KDTree join） | ~1140 | ✅ |
| `demography.py` | CNKI 统计数据库人口/供暖面积提取（三层 fallback） | ~840 | ✅ |
| `weather_mapper.py` | Haversine 最近 xauat 气象站匹配 + 典型年/设计参数提取 | ~770 | ✅ |
| `price_deriver.py` | 8760h TOU 电价推导（全国默认 + 省数据） | ~270 | ✅ |
| `validation.py` | 6 项生成后校验（U 值、高度、面积、覆盖率、热工参数范围/枚举） | ~550 | ✅ |
| `constants.py` | GB 50736 表（160 条）+ 年代分布 + OSM 标签映射 + 逐栋热工类型级查表（qf 分类型/kr/末端/人均面积/DHW 定额/schedule 映射） | ~610 | ✅ |
| `gpkg_writer.py` | GeoPackage 写入（写前删旧文件，防 SQLite 膨胀）——buildings 层 39 列白名单（含 24 项 Tier 1 + building_type/era/climate_zone） | ~225 | ✅ |
| `meta_writer.py` | meta JSON 写入（含 demographics、weather、prices 摘要 + building_stats 可选块） | ~130 | ✅ |
| `connector.py` | 建筑-道路冷凝：建筑质心投影到最近道路段，聚类为需求节点，生成星形支管 | ~270 | ✅ |
| `tile.py` | gpkg → GeoJSON → tippecanoe → mbtiles → pmtiles（多 gpkg 合并：{city}.gpkg + {city}_legacy_network.gpkg） | ~330 | ✅ |
| `legacy_generator.py` | 虚拟既有供热资产生成器——CNKI 标定（L1）/自身推导（L2）生成存量管网、热源、换热站，输出 legacy_meta.json + legacy_network.gpkg | ~640 | ✅ |
| `cli.py` | CLI 入口——`compose` + `tile` + `legacy` + `virtual` 子命令 | ~330 | ✅ |
| `__main__.py` | `python -m composer` 入口 | ~5 | ✅ |
| `types.py` | contracts/physical.py 的薄 re-export 层 | ~30 | ✅ |

## 公开接口

```python
from composer import compose_city           # 主编排
from composer import connect_buildings_to_roads  # 建筑-道路冷凝
from composer import read_gba_buildings     # GBA 加载
from composer import read_city              # OSM 加载
from composer import generate_buildings     # 建筑属性生成
from composer import assign_building_types_from_raster  # Stage 4 raster → building_type (程序化城市)
from composer import find_station           # 气象站匹配
from composer import validate, validate_weather  # 校验
from composer import write_spatial, write_meta   # 输出
from composer.legacy_generator import (
    generate_legacy,          # 虚拟既有资产生成（存量管网/热源/换热站）
    build_calibration,        # L1 CNKI / L2 虚拟标定装配
    write_legacy_meta,        # legacy_meta.json 输出
    write_legacy_gpkg,        # legacy_network.gpkg 输出（4 图层）
)
```

## 数据流

```
data/external/                    data/processed/
  ├── gba/        ──→ gba_reader      ├── osm/*.pbf  ──→ osm_reader
  └── raw/                              ├── buildingdata-xauat.db ──→ weather_mapper
                                        └── statistical-data-cnki.db ──→ demography
                                              │
                                              ▼
                                    building_factory  ←── constants.py
                                    price_deriver
                                    validation
                                    connector (← buildings + roads → demand nodes + branch pipes)
                                              │
                                              ▼
                                    data/composed/city/{city}/
                                      ├── {city}.gpkg          (gpkg_writer——buildings 层 39 列含逐栋热工参数)
                                      ├── {city}_meta.json     (meta_writer——含 building_stats zone 聚合)
                                      ├── {city}_legacy_meta.json    (legacy_generator, 可选)
                                      ├── {city}_legacy_network.gpkg (legacy_generator, 可选)
                                      └── {city}.pmtiles       (tile.py, 可选)
                                    data/composed/cities.json
```

`{city}_meta.json` 的 `building_stats` 块（2026-08-10 spec）：按 zone 聚合 design_heat_load_kW（qf 分类型附录 6-1，含 5% 管网损失不重复加）/ dhw_avg_load_kW（T=24 简化）/ persons / heated_floor_area_m2 / simultaneity_factor_kr（附录 6-4 按人数插值）——**优化层预备**（LP 未消费；npz 扩展点已实现，2026-08-11 起 npz 增加 design_heat_load_kW / dhw_avg_load_kW / persons 3 数组，forge ComposeOutput 同步声明，见 spec §4.2 注记与 `docs/superpowers/specs/2026-08-11-building-stats-consumption-design.md`）。

legacy 存量资产生成（`composer legacy 西安`）：CNKI 供热指标标定（L1）或城市自身推导（L2），产物被 forge 读取填入 ScenarioModel（legacy_network / existing_sources / substations），激活优化层 C16/C17 与利旧评分；详见 `docs/superpowers/specs/2026-08-01-virtual-legacy-network-design.md`。

## 运行

```bash
uv run python -m composer compose 西安          # 全量 8 步
uv run python -m composer compose 西安 --seed 42
uv run python -m composer tile 西安              # gpkg → pmtiles
uv run python -m composer legacy 西安            # 虚拟既有供热资产生成（可选；--seed 可覆盖 compose 种子）
```

依赖：geopandas>=1.0, pyogrio>=0.9, shapely>=2.0, pyproj>=3.6, scikit-learn>=1.5。tile 子命令额外需要 tippecanoe + pmtiles CLI。

## 关键设计决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 建筑数据源 | GBA.Polygon 为主，OSM 辅助标签 | 覆盖 55x，高度 100% vs OSM 0.5-12% |
| GBA-OSM 标签转移 | 50m KDTree join | 保守阈值，避免错配 |
| 空间相关性 | landuse 多边形级别统一 era | 同小区同年代 |
| 输出格式 | GeoPackage (空间) + JSON (非空间) | 各司其职 |
| 小建筑 | 不过滤 | 交给 forge OPTICS 聚类处理 |
| 合成填充 | GBA 路径关闭，OSM 路径保留 | GBA 覆盖完整 |
| composed 数据 | gitignored | 频繁演变不宜进 repo |
| 能源价格 | 全国默认，后期填省数据 | V1 可跑 |
| 逐栋热工参数 | 静态参数存值 + 时变曲线存 seed（building_factory Step 6） | 数据量 ~5B/栋 vs 逐时曲线不可行；seed 确定性可复现（见 `contracts/schedule.py`） |
| 设计热负荷口径 | qf 按 building_type 分类型查附录 6-1（非居住档） | 居住档低估商业/公共 30-100% |
| tn_C 语义 | None 默认回退类型（非 20.0 哨兵） | 20.0 哨兵吞 industrial 显式值（静默 4°C 误差） |

## 已知限制

- GBA 检测大量小型附属结构（mean n_floors 1.4），小建筑在 forge OPTICS 阶段聚类
- 能源价格全用全国默认值（待省份数据填充）
- 32 个 xauat 站缺 typical_year，composer 设为 None，下游需 synthetic weather
- GBA 和 OSM 间有 15-70m 空间偏移（不影响建筑-道路对齐）
- building_stats 的 dhw_avg_load 用 T=24h/tl=5°C 简化（见 pipeline._compute_building_stats docstring；办公/商业应为 8~10h，时段平均负荷被低估 ~2.4–3×，dhw_T_h kwarg 可覆盖）

## 上下文引用

- 全局约定 → [../CLAUDE.md](../CLAUDE.md)
- contracts → [../contracts/CLAUDE.md](../contracts/CLAUDE.md)
- 设计规格 → [docs/superpowers/specs/2026-07-16-composer-design.md](../docs/superpowers/specs/2026-07-16-composer-design.md)
- 实现计划 → [docs/archived/plans/2026-07-16-composer-plan.md](../docs/archived/plans/2026-07-16-composer-plan.md)
- 下游消费方 → forge/（读 gpkg + meta.json → ScenarioModel）
