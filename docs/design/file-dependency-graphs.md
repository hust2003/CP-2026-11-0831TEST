# 文件依赖关系图

仅含 git 追踪文件。边方向：A → B 表示 A 依赖（引用/导入）B。

## 文档层依赖

```mermaid
flowchart TB
    subgraph toplevel["根目录文档"]
        CLAUDE[CLAUDE.md]
        HANDOFF[HANDOFF.md]
        INSIGHTS[INSIGHTS.md]
        PLANNED[PLANNED.md]
        DECISIONS[DECISIONS.md]
    end

    subgraph design["docs/design/"]
        arch-overall[architecture-overall.md]
        arch-team[architecture-for-team.md]
        arch-supervisor[architecture-for-supervisor.md]
        if-contracts[interface-contracts.md]
        complexity[complexity-analysis.md]
        team-alloc[team-allocation.md]
        alternatives[alternatives-considered.md]
        report-module[report-strategy.md]
        key-assumptions[key-assumptions.md]
    end

    subgraph deriv["docs/derivations/"]
        deriv-algo[algorithm/ 01-19]
        deriv-phys[physics/ A1-H1 + _shared/]
        deriv-arch[architecture/ D1-D4]
        deriv-x[cross-disciplinary/ X3-X5]
        deriv-ref[reference/ references.md<br/>176 citations]
    end

    subgraph lit["ref/literature/analysis/"]
        lit-01[01-filter.md]
        lit-02[02-sorted.md]
        lit-04[04-cross-disciplinary.md]
        lit-05[05-report-citations.md]
        lit-06[06-dhw-supplement.md]
        lit-06g[06-guidelines.md]
    end

    subgraph topic["ref/topic/"]
        cabr-profile[cabr-profile.md]
    end

    subgraph specs["docs/superpowers/"]
        specs-dir[specs/]
        plans-dir[plans/]
    end

    subgraph pkg-claude["Per-package CLAUDE.md (10 files)"]
        pkg-all[thermanexus/*/ api/ frontend/ 等]
    end

    %% === Top-level doc dependencies ===
    CLAUDE --> arch-overall
    CLAUDE --> arch-team
    CLAUDE --> arch-supervisor
    CLAUDE --> if-contracts
    CLAUDE --> complexity
    CLAUDE --> team-alloc
    CLAUDE --> alternatives
    CLAUDE --> lit-01
    CLAUDE --> lit-02
    CLAUDE --> lit-04
    CLAUDE --> lit-05
    CLAUDE --> cabr-profile
    CLAUDE --> specs-dir

    HANDOFF --> arch-overall
    HANDOFF --> arch-team
    HANDOFF --> arch-supervisor
    HANDOFF --> complexity
    HANDOFF --> if-contracts
    HANDOFF --> deriv-algo
    HANDOFF --> deriv-arch
    HANDOFF --> deriv-x

    PLANNED --> INSIGHTS
    PLANNED --> DECISIONS
    PLANNED --> deriv-algo
    PLANNED --> deriv-phys

    INSIGHTS --> complexity
    INSIGHTS --> cabr-profile
    INSIGHTS --> lit-02
    INSIGHTS --> lit-04
    INSIGHTS --> lit-06
    INSIGHTS --> deriv-algo
    INSIGHTS --> deriv-arch

    DECISIONS --> CLAUDE
    DECISIONS --> deriv-algo
    DECISIONS --> deriv-arch
    DECISIONS --> lit-01
    DECISIONS --> lit-02

    %% === Design doc dependencies ===
    arch-team --> arch-overall
    arch-supervisor --> arch-overall
    report-module --> arch-overall
    team-alloc --> arch-overall
    alternatives --> arch-overall
    key-assumptions --> arch-overall
    key-assumptions --> arch-team
    key-assumptions --> deriv-phys
    key-assumptions --> deriv-algo

    arch-overall --> deriv-algo
    arch-overall --> deriv-arch
    arch-overall --> deriv-x
    arch-overall --> if-contracts
    arch-overall --> complexity

    if-contracts --> pkg-all

    %% === Derivation internal ===
    deriv-phys --> deriv-shared[_shared/]
    deriv-algo --> deriv-phys
    deriv-algo --> deriv-x
    deriv-x --> deriv-algo
    deriv-arch --> arch-overall
    deriv-algo -.-> deriv-ref
    deriv-phys -.-> deriv-ref
    deriv-arch -.-> deriv-ref
    deriv-x -.-> deriv-ref

    %% === Literature internal ===
    lit-02 --> lit-01
    lit-05 --> lit-01
    lit-05 --> lit-02
    lit-05 --> lit-04
    lit-06 --> lit-02

    %% === Specs & plans ===
    specs-dir --> arch-overall
    plans-dir --> specs-dir

    %% === Per-package CLAUDE.md ===
    pkg-all --> CLAUDE
    pkg-all --> if-contracts
```

**边约定**：实线箭头 → 为显式依赖（markdown 链接或 import）；虚线箭头 `-.->` 为共享引用数据库（所有推导文档均引用 `references.md`，仅画代表性边）。

## 源代码层依赖

```mermaid
flowchart TB
    subgraph py["thermanexus/ (Python)"]
        cfg[config/models.py<br/>zero internal deps]
        phys-b[physics/building.py]
        phys-p[physics/piecewise.py]
        analysis-d[analysis/decision.py]
        cfg-init[config/__init__.py]
        phys-init[physics/__init__.py]
        analysis-init[analysis/__init__.py]
    end

    subgraph ts["frontend/ (TypeScript)"]
        ts-types[types/scenario.ts]
        ts-api[lib/api.ts]
        ts-onnx[lib/onnx.ts]
        ts-layout[app/layout.tsx]
    end

    subgraph api["api/ (FastAPI, planned)"]
        api-schemas[schemas.py]
        api-routes[routes/*.py]
    end

    subgraph tests["tests/"]
        t-config[test_config.py]
        t-building[test_building.py]
        t-piecewise[test_piecewise.py]
        t-decision[test_decision.py]
        t-cabr[test_cabr_platform.py]
        fix-cabr[cabr_platform_defaults.py]
    end

    subgraph cfgfiles["config/"]
        cfg-json[default.json<br/>small_city_clean.json<br/>southern_new_build.json]
    end

    %% Python internal
    cfg-init --> cfg
    phys-init --> phys-b
    analysis-init --> analysis-d

    %% Tests → source
    t-config --> cfg
    t-building --> phys-b
    t-piecewise --> phys-p
    t-decision --> analysis-d
    t-cabr --> phys-b
    t-cabr --> fix-cabr

    %% TypeScript internal
    ts-api --> ts-types

    %% Cross-stack contract
    ts-types -.-> cfg
    ts-api -.-> api-routes

    %% API → core
    api-schemas -.-> cfg
    api-routes -.-> cfg

    %% Config → schema
    cfg-json -.-> cfg
```

**边约定**：实线 → 为 Python/TypeScript import；虚线 `-.->` 为手动同步（TS 类型 ↔ Pydantic 模型）或 HTTP 依赖（frontend → API，API → core）。仅显示已实现文件；`optimization/`、`data/`、`control/`、`visualization/` 当前为 `__init__.py` 空壳，未画出。

## 文献处理流水线

```mermaid
flowchart LR
    search[Scopus/超星/Crossref<br/>检索] --> raw[retrieval/ 原始输出]
    raw --> filter[analysis/01-filter.md<br/>71篇 → 3级评估]
    filter --> sorted[analysis/02-sorted.md<br/>阅读顺序 + 设计洞察]
    filter --> cross[analysis/04-cross-disciplinary.md<br/>9领域跨学科侦察]
    sorted --> citations[analysis/05-report-citations.md<br/>90条引用清单]
    cross --> citations
    sorted --> dhw[analysis/06-dhw-supplement.md<br/>DHW独立性补充]
    filter --> ris[ris-filter/*.ris<br/>CN标注 + L1全文链接]
    ris --> fulltext[fulltext/*.md<br/>Elsevier MD + CN翻译]
    sorted --> guidelines[analysis/06-guidelines.md<br/>文献使用规范]
```
