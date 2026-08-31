# Literature System — ThermaNexus

温故知新项目的文献调研系统。分析产出集中在 `analysis/` 子目录。

## Directory Structure

```
ref/literature/
├── README.md                         # This file
│
├── analysis/                         # 精选分析（source of truth）
│   ├── 01-filter.md                  # Phase 1: 论文三层次评估（must/worth/skip）
│   ├── 02-sorted.md                  # Phase 1: 推荐阅读顺序 + 设计洞察
│   ├── 04-cross-disciplinary.md      # Phase 2: 跨学科 scout
│   ├── 05-report-citations.md        # Phase 3: 统一报告引用图
│   ├── 06-dhw-exergy-cascade-supplement.md  # 生活热水㶲级联补充
│   └── 06-guidelines.md              # 文献调研指南
│
├── gap-literature/                   # 按缺口分组的文献索引（2026-07-30 新增）
│   ├── 03-temperature-cascade.md     # 温度梯级利用
│   ├── 04-legacy-retrofit.md         # 利旧匹配
│   ├── 06-gas-chp.md                # GasCHP 热电耦合
│   ├── 07-electric-coupling.md      # "以电定热"+储热套利
│   ├── 13-14-large-deltaT.md        # 大温差换热+传输温降
│   ├── 15-hydraulic.md              # 水力工况在线约束
│   └── 16-substation.md             # 换热站缺失
│
└── ris-retrieval/                    # RIS 书目记录 + 已下载全文
    ├── combined_2026-latest.ris
    ├── *.ris                         # 单篇书目记录
    └── fulltext/                     # 已下载全文（Markdown）
```

## Gap Literature Quick Links

| Gap | File | Priority |
|-----|------|----------|
| #3 温度梯级利用 | [gap-literature/03-temperature-cascade.md](gap-literature/03-temperature-cascade.md) | 🟡 中（竞赛核心差异化） |
| #4 利旧匹配 | [gap-literature/04-legacy-retrofit.md](gap-literature/04-legacy-retrofit.md) | 🟡 中 |
| #6 GasCHP | [gap-literature/06-gas-chp.md](gap-literature/06-gas-chp.md) | 🟡 中 |
| #7/#18 "以电定热" | [gap-literature/07-electric-coupling.md](gap-literature/07-electric-coupling.md) | 🟡 中 |
| #13-#14 大温差+温降 | [gap-literature/13-14-large-deltaT.md](gap-literature/13-14-large-deltaT.md) | 🔴 高（新发现）|
| #15 水力工况 | [gap-literature/15-hydraulic.md](gap-literature/15-hydraulic.md) | 🔴 高（新发现）|
| #16 换热站 | [gap-literature/16-substation.md](gap-literature/16-substation.md) | 🟡 中 |

## Which File to Read When

| Task | Read |
|---|---|
| Understand what literature we have | `analysis/01-filter.md`（三层次表） |
| Start reading papers | `analysis/02-sorted.md`（推荐阅读顺序 + 设计洞察） |
| Understand design decisions driven by literature | `analysis/02-sorted.md`（领域洞察）+ `analysis/04-cross-disciplinary.md`（跨学科） |
| Write the competition report | `analysis/05-report-citations.md` — 按章节跟进 |
| Supplementation & guidelines | `analysis/06-dhw-exergy-cascade-supplement.md` + `analysis/06-guidelines.md` |

## Pipeline

```
Search (Scopus/超星/Crossref)
  → analysis/01-filter.md（三层次评估: must/worth/skip）
    → analysis/02-sorted.md（阅读顺序 + 设计洞察）
    → analysis/04-cross-disciplinary.md（跨学科 scout）
      → analysis/05-report-citations.md（统一报告引用图）
        → Competition report
```

## Convention

- All analysis files: UTF-8 LF, markdown, 4-space indent
- 项目术语首次出现时标注中英文
- 参考文献使用作者-年份制

## 历史说明

早期版本曾包含 `retrieval/`（原始检索产物）、`ris-filter/`（RIS 书目记录）、`fulltext/`（下载全文）、`cn/`（中文翻译）等子目录。上述中间产物已清理，仅保留分析产出 `analysis/` 作为 source of truth。
