# #15 水力工况在线约束

当前水力校核是后验检查（Hardy-Cross 迭代），非 LP 约束。LP 可能产生水力不可行解（压降/流速超限）。演讲将"热网水力工况"列为 AI 控制层核心。

## 核心文献

### 已有分析文献（analysis/）

| 文献 | 来源 | 关键点 | 全文 |
|------|------|--------|------|
| Wang H. et al. (2018) — *Energy Convers. Manag.* 66引 | 01-filter 🟢#34 ❌ | 多热源+环网+可再生能源水力优化——反证热-水力解耦务实 | ❌ |
| Wang Y. et al. (2017) — *Energy* 79引 | 01-filter 🟢#35 ❌ | 水力交叉点随热源出力偏移——GRG 泵控节能 20-65% | ❌ |
| Wang X. et al. (2021) | 01-filter 🟢#2 ❌ | Darcy-Weisbach 分段线性化→LP 约束 | ❌ |

### 水力-热力耦合（新增）

### 水力优化方法

| 文献 | 来源 | 关键点 |
|------|------|--------|
| 杨红等 (2022) 分布式能源 7阅读 | 超星 新 | 多热源集中供热系统水力性能优化——图论方法 |
| Wang X. et al. (2021) | 01-filter 🟢#2 ❌ | Darcy-Weisbach 分段线性化→LP 约束 |
| 周守军等 (2012) 北京工业大学学报 | 06-supplement #25 | 供温+流量双变量非线性规划 |
| Van Oevelen T. (2023) — *Smart Energy* 22引 | Scopus 新 | 降低 DH 峰值负荷和回温的智能控制器 |

### MPC 在水力调控中的应用

| 文献 | 来源 | 关键点 |
|------|------|--------|
| Sibeijn M. (2025) — *IEEE TCST* 8引 | Scopus 新 | DH 产消者经济非线性 MPC |
| Zhao J. (2019) — *Energies* 11引 | Scopus 新 | DH 网络时滞 CFD 分析 |

## 设计参考

### 当前代码

```python
# solver.py: 后验检查
result = check_hydraulic_feasibility(
    HydraulicInput(model, source_dispatch, ...)
)  # Hardy-Cross 迭代

# 迭代回退路径 (solver.py 361+)
model → solve LP → hydraulic check → viol? → adjust bounds → re-solve
```

### 方案

1. 将关键管道流速上限线性化为 LP 约束（SOS2 分段线性化 Darcy-Weisbach）
2. 或在求解后自动迭代（已有 `solve_with_hydraulic_feedback()` 生成器）
3. 演讲中强调的"水力工况"作为控制层——需在线计算
