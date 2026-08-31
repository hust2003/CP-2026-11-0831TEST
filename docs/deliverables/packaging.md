# 工程文件结构核查 + 赛题命名打包说明（S12 T4）

> 对齐赛题 §五（工程文件：可运行的完整算法源代码包——标准化结构目录、主程序、函数库、
> 参数配置文件 + 输入输出数据集及说明）与 §八(二)（命名规范 + 报名表同步报送）。
> 核查日期：2026-08-07（S12 T4）；2026-08-08 总体验收审计复核（§2.3/§2.4 更新）。
> 提交邮箱：niuweitao97@163.com。

## 1. 工程文件结构核查（源代码包）

### 1.1 标准化结构（主程序 / 函数库 / 参数配置分离）✅

```
CP-202611-ThermaNexus/
├── orchestration/            ← 主程序层（唯一后端服务 :8002）
│   ├── api/main.py           ← 服务入口（uvicorn orchestration.api.main:app）
│   ├── api/routes/           ← HTTP 端点（薄壳，零业务逻辑）
│   ├── core/                 ← 编排：planning/pipeline/闭环/评价（进程内组合）
│   └── backends/             ← SimulatorBackend（in-process 驱动 thermasim）
├── thermanexus/              ← 函数库 1：核心计算（零 web 依赖）
│   ├── physics/  data/  forge/  optimization/  control/  analysis/
├── thermasim/                ← 函数库 2：物理仿真（2R1C + 非线性水力 + 生成）
├── contracts/                ← 函数库 3：共享契约（纯 Pydantic，零内部依赖）
├── composer/                 ← 函数库 4：城市合成管线（外部数据唯一注入点）
├── scripts/                  ← 主程序：实验/标定/一键启动
│   ├── start_dev.sh          ← 一键启动（orchestration :8002 + frontend :3000）
│   └── build-db-*.py, s*.py, mix_batch.sbatch, evaluate_plan.py …
├── data/
│   ├── config/               ← 参数配置文件（training.yaml / scenarios.yaml / scenario_defaults.yaml）
│   ├── derived/{scenario_id}/scenario.json  ← 场景参数（单文件自含，seed 锚）
│   ├── processed/*.db        ← 统计数据库（xauat/cnki，LFS，可复现）
│   └── external/weather/*.parquet          ← ERA5 气象（本地化逐时）
├── frontend/                 ← 前端（Next.js 16，/api 代理到 :8002）
├── tests/                    ← 测试（pytest --cov-fail-under=80）
├── pyproject.toml / uv.lock  ← 依赖锁定（uv sync 一键还原）
└── docs/                     ← 设计/推导/实验报告（含本交付物文档）
```

主程序与函数库分离：`orchestration/api`（HTTP 壳）+ `scripts`（任务入口）为薄主程序；
四函数库（thermanexus / thermasim / contracts / composer）按依赖规则单向引用（见 CLAUDE.md
依赖图，硬规则 1–8 禁止交叉 import）；配置参数与核心逻辑解耦（场景 JSON 单文件自含 +
`data/config/*.yaml`，代码零硬编码参数）。

### 1.2 可运行性核查 ✅

| 核查项 | 命令 | 状态 |
|---|---|---|
| 依赖还原 | `uv sync --group dev` | ✅（S12 worktree 已验证） |
| 后端启动 | `uv run uvicorn orchestration.api.main:app --port 8002` | ✅ 冒烟 /health 返回 ok |
| 前端启动 | `cd frontend && npm run dev` | ✅ :3000 |
| 一键启动 | `bash scripts/start_dev.sh`（all/backend/frontend） | ✅ 脚本存在且路径自定位（$BASH_SOURCE 取 ROOT） |
| 单测+覆盖率 | `uv run pytest --cov-fail-under=80` | ✅ CI 门禁 |
| lint/type | `ruff check` + `mypy --strict` + `tsc --noEmit` | ✅ CI 门禁 |
| 数据复现 | `uv run python scripts/build-db-xauat.py --verify` / `build-db-cnki.py` | ✅ 构建器 + 校验模式 |
| 场景复现 | `uv run python scripts/regenerate_scenarios_s2.py --only-verify` | ✅ zones/pipes 一致性断言 |

> 打包注意事项：`data/derived/` 与 `data/composed/s9/` 为 gitignored 派生产物——
> 提交源代码包时**按场景打包**（`data/derived/{xian-001,virtual-small-001,wuhan-001,chengdu-001}/` 含
> scenario.json 与 cache），不打包 `.venv/`、`node_modules/`、`runs/` 历史实验与超大中间文件
> （可运行性由 uv sync + 脚本复现保证）。

## 2. 提交物打包（赛题 §八(二) 命名规范）

### 2.1 命名模板（原文）

> 文件名统一署名 **"揭榜挂帅+XX学校+题目名称+参赛者（参赛团队名）"**

- 题目名称 = **面向供热格局变革的城镇供热源荷匹配与规划寻优模型构建**（赛题 §二 官方题目原文）
- 学校 / 团队名：**西安建筑科技大学（待队长确认——TODO，O6 提交日双人复核）** /
  **ThermaNexus（待队长确认——TODO，O6 提交日双人复核）**
- 示例：`揭榜挂帅+西安建筑科技大学+面向供热格局变革的城镇供热源荷匹配与规划寻优模型构建+ThermaNexus`

### 2.2 分类打包（按文件分类分别打包发至 niuweitao97@163.com）

| 包 | 内容 | 说明 |
|---|---|---|
| 包 1：材料文档 | PPT 作品简介（导出 pptx）+ 研究报告 PDF + 仿真结果数据表（xlsx/csv） | 命名前缀 `材料文档` |
| 包 2：工程文件 | 源代码包（§1 结构）+ 输入输出数据集（`data/derived/` 四场景 + 数据库 + 说明文档 `datasets.md`） | 命名前缀 `工程文件`；`.venv/node_modules/LFS 大文件除外` |
| 包 3：报名表 | **经报名系统审核通过的报名表扫描件**（盖章版，信息与系统完全一致） | 与作品同步报送（§八(二) 强制） |

### 2.3 打包步骤（提交日执行，队长/技术组长双人复核）

```bash
# 1) 冻结代码（合并 S12 分支到 main 后）
git checkout main && git pull && git tag submission-2026-0915
# 2) 源代码包（排除运行产物）
git archive --format=tar --prefix=CP-202611-ThermaNexus/ submission-2026-0915 \
  | gzip > "工程文件_揭榜挂帅+西安建筑科技大学+面向供热格局变革的城镇供热源荷匹配与规划寻优模型构建+ThermaNexus_源代码.tar.gz"
# 3) 数据集包（四场景 derived + 说明 + 口径验证产物）
tar -czf "工程文件_..._数据集.tar.gz" data/derived/{xian-001,virtual-small-001,wuhan-001,chengdu-001} \
  data/derived/{b2_incremental_verify.json,b3_summer_verify_xian-001.json} \
  data/processed/*.db data/external/weather/ docs/deliverables/datasets.md data/derived/README.md
# 4) PDF/PPTX/XLSX 从 docs/deliverables/*.md 导出（pandoc/typora + xlsx 直搬 simulation-tables.md）
# 5) 报名表扫描件随邮件附送；发送后保存回执
```

### 2.4 提交前核对（checklist.md O1–O7 联动）

- [x] O1 报名审核状态确认——✅ 已报（用户确认 2026-08-07；§八(一)(4) 窗口 5/30–6/30 已关闭）；
      盖章扫描件随 O6 同步报送（§八(二) 强制）
- [x] O2 do-nothing 基线重建——✅ 已完成（B2，2026-08-07）：增量 IRR 15.83% / 静态回收期 6.24 年
      可引用（b2-legacy-baseline.md）
- [ ] O4 PPT/PDF 导出完成，图表插入（报告五章配图：Pareto/容量配置/能流图/管径分布）
- [ ] O6 命名核对（双人复核"揭榜挂帅+学校+题目+团队名"逐字一致；学校/团队名待队长确认 TODO）
      + 回执保存
