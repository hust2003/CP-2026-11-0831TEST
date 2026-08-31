# #6 GasCHP 热电耦合

燃气热电联产缺失，无法建模燃气电厂热电耦合衰减场景。

## 现状

- `CoalCHP` 已实现——背压式凸多边形可行域（ConvexHull）
- `GasBoiler` 已实现——纯热源，无电出力
- **无 `GasCHP` 子类**——燃气电厂既有热出力也有电出力，需要建模

## 核心文献

### 已有分析文献（analysis/）

| 文献 | 来源 | 关键点 | 全文 |
|------|------|--------|------|
| Lahdelma & Hakonen (2003) — *Omega* 198引 | 01-filter 🟡#5 ❌ | Power Simplex 算法——利用 CHP LP 特殊结构实现 21-190x 加速 | ❌ |
| Bischi et al. (2014) — *Applied Energy* 280引 | 01-filter 🟡#22 ✅ | CCHP MILP 中分段线性 COP/效率曲线——工程有效性验证 | ✅ |

| 文献 | 来源 | 关键点 | 全文 |
|------|------|--------|------|
| **Żymełka P. (2021)** — *Energy Conversion and Management* 42引 | **Scopus 新** | **燃气 CHP 短期调度 + 储热——优化算法+预测模型，最直接参考** | ❌ |
| Yokoyama R. (1995) — *Journal of Eng. for Gas Turbines and Power* 21引 | Scopus 新 | 燃气轮机 CHP 多目标优化机组容量 | ❌ |
| Savola T. (2007) — *Applied Thermal Engineering* 53引 | Scopus 新 | 小型 CHP 电厂 MINLP 优化提高发电量 | ❌ |
| Thorin E. (2005) — *Applied Energy* 118引 | Scopus 新 | 竞争市场环境下 CHP 系统长期优化 | ❌ |

### 中文文献（超星）

| 文献 | 关键点 |
|------|--------|
| 牛纪德等 (2016) 暖通空调 54阅读 | 蓄能对燃气 CCHP 系统配置及运行经济性影响 |
| 刘祥源等 (2004) 燃气轮机技术 | 燃气-蒸汽联合循环热电冷联产优化运行（清华大学） |
| 陶光跃等 (2022) 东南大学学报 | 含燃气锅炉的热电厂综合能源系统低碳设计优化 |
| 罗艳红等 (2018) 电力系统自动化 | 含 CHP+燃气锅炉的能量枢纽 MILP 配置优化 |

## 实现方案

参考 CoalCHP 的 ConvexHull 框架：

```python
class GasCHP(HeatSource):
    """Gas-fired combined heat and power plant.
    
    Gas turbine with heat recovery steam generator.
    Different P/H ratio vs coal CHP.
    """
    grade = "high"
    fuel_type = "natural_gas"
    # 背压式燃气轮机：电热比 α ≈ 0.50-0.70 (vs coal 0.20)
    # 修改 convex hull 顶点参数
```

不同之处：
- `fuel_type = "natural_gas"` 
- `emission_factor` 不同
- 不同的 `feasible_region()` 凸包（燃气轮机热电比 ~0.5-0.7，燃煤 ~0.2）
- 更快的 ramp_rate（燃气轮机可 5-10%/min，燃煤 3%/h）
- `decay_schedule` 用于模拟燃气电厂压减情景（演讲：*"五年后可能降至 50%"*）
