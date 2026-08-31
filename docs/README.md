# 文档

## 目录结构

```
docs/
├── design/                     # 架构级文档（跨模块设计决策、策略、团队分工）
│   ├── architecture-overall.md — 总体架构：三组件闭环、数据流、Pareto 方法
│   ├── architecture/           # 架构子文档集
│   ├── topology-methods.md     # 管网拓扑优化方法
│   └── ...                     # 竞争格局、团队分配、ML 设计等（历史文档见 docs/archived/）
├── derivations/                # 数学推导论证（algorithm/physics/architecture/cross-disciplinary）
│   ├── TOC.md                  # 推导总目（64 ✅ + 10 🔲）
│   ├── reference/references.md # 引文总目（176 条）
│   ├── reference/verification-report.md
├── demo/                       # 演示走查脚本与基线记录（demo-script.md、s1-network-restructure-baseline.md）
├── superpowers/
│   └── specs/                  # 设计规格（29 份）
├── archived/                   # 历史废弃文档（sprint 计划、INSIGHTS 旧日志、接口契约等）
├── tutorial/                   # 先修知识教程（P1–P19，19 份）
├── ip/                         # 知识产权产出计划（论文/专利/软著）
└── meetings/                   # 会议纪要
```

包级和模块级文档以 docstring 形式内嵌在对应代码文件中（`thermanexus/`、`thermasim/`、`contracts/`、`composer/`），可通过 `pdoc` 自动生成 → `docs/api/`。
