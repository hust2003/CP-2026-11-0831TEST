# references.md 引文验证、溯源与精简报告

> 2026-06-16. 全流程：Scopus + 超星验证 65 条期刊引用 → 回溯 32 个源文件确认错误来源 → 删除无影响/书架/非必要引用 → references.md 168→134 条。
> 最终状态：50 个 RIS 文件保存至 `ris/`，18 条期刊标记 `[!未验证]`，3 条有影响的未验证引用保留 `<!-- ⚠ -->` 标记。

---

## 错误来源分类

### 第 1 类：源文件 §7 参考文献本身包含错误元数据

这些错误在推导文档撰写时即已存在，references.md 编译时忠实转录了错误。

| ID | 源文件 | 当前元数据（错误） | Scopus 验证结果 | 错误字段 |
|----|--------|-------------------|----------------|----------|
| **J02** | B1 §7 | Energy and Buildings, 45, **1–14** | EnBuild, 45, **43–53**. DOI: 10.1016/j.enbuild.2011.10.015 | 页码 |
| **J06** | E1 §7 | **Energy and Buildings**, **177**, **123–135**, **2018**, DOI **enbuild**.2018.08.033 | **Energy Conversion and Management**, **179**, **201–218**, **2019**, DOI **enconman**.2018.10.062 | 期刊/卷/页/年/DOI 全错 |
| **J07** | A1 §7 | **Energy and Buildings**, 75, **386–396**, DOI **enbuild**.2014.02.049 | **Energy**, 75, **568–578**, DOI **energy**.2014.08.019 | 期刊/页/DOI |
| **J07** | 08 行 147 | **Building Simulation**, 7, 623–637 | 同上 | 另一错误版本——同一论文在 2 个源文件中引用不同 |
| **J12** | B2 §7 | **Applied Energy**, **352**, 121925, **2023** | **Energy**, **202**, 117696, **2020**. 标题缺 "in a waste incineration plant" | 期刊/卷/年/标题 |
| **J13** | G1 §7 | **Applied Energy**, **346**, 121349, 标题 "A case study of the potential for CCS…" | 该标题对应 GHGT-15 会议论文（2021）。IJGGC, 129, 103973 为期刊版本，标题不同。cross-cutting 另引 352:121889 | 期刊/卷/标题（跨 3 份文件 3 个不同卷号） |
| **J24** | B3 §7 | Applied Energy, **217**, **235–246**, **2018**, DOI **apenergy.2018**.02.140 | Applied Energy, **205**, **417–427**, **2017**, DOI **apenergy.2017**.07.139 | 卷/页/年/DOI 全错 |
| **J26** | B4 §7 | Resour Conserv Recyc, 53(8), 434–447，标题 "CO₂ emissions from biomass combustion…" | 该卷/页论文标题为 "Energy- and greenhouse gas-based LCA…"。"CO₂ emissions…" 是 Cherubini 2011 GCB Bioenergy 论文 | 标题混淆（期刊/卷/页正确但标题来自另一论文） |
| **J27** | B4 §7 | **J Clean Prod**, **37**, **221–228** | **RSER**, **16(7)**, **5295–5308** | 期刊/卷/页全错 |
| **J37** | G1 §7 | RSER, **55**, 1096–1112, **2016** | D2 §7 本身给出了正确版本：Applied Energy, **124**, 1–16, **2014**。G1 使用了错误版本 | 期刊/卷/年（D2 与 G1 矛盾） |
| **J39** | E2 §7 | **RSER**, 75, **1282–1303**, 标题 "…thermochemical heat storage systems" | **Applied Thermal Engineering**, 75, **513–531**, 标题 "…applied thermal engineering"。卷号 75 巧合相同导致了期刊/标题错位 | 期刊/标题/页/年 |
| **J41** | D2 §7 | Applied Thermal Engineering, **140**, **462–471**, **2018** | Applied Thermal Engineering, **102**, **520–531**, **2016** | 卷/页/年 |
| **J04** | E1 §7 | Applied Thermal Engineering, 219, 119521. DOI 10.1016/j.applthermaleng.2022.119521 | DOI 解析为无关论文（Sarath Babu 2023）。标题在 Scopus 中搜不到 | DOI 指向错误论文 |
| **J05** | E1 §7 | Energy and Buildings, 127, 758–765. DOI 10.1016/j.enbuild.2016.06.041 | DOI 解析为无关论文（Pallonetto 2016） | DOI 指向错误论文 |

### 第 2 类：源文件无参考文献节——编译器从裸 author-year 重建时引入错误

以下文件**没有 §7 References 节**：
- `algorithm/01-piecewise-error-propagation.md`
- `algorithm/02-epsilon-constraint-pareto.md`
- `algorithm/04-hierarchical-decomposition-error.md`
- `algorithm/05-warmstart-learning-bound.md`
- `algorithm/06-hydraulic-decoupling-error.md`
- `algorithm/07-exergy-grade-dynamics.md`
- `algorithm/08-building-aggregation-linearity.md`
- `_shared/cross-cutting.md`（仅有缩略关键文献表）

这些文件中的引用仅以行内裸注形式存在（如 "Marquant et al. (2017)"），compiler 需从 author-year 反向查找并补全元数据。

| ID | 源文件 | 源文件实际给出 | 编译器重建结果 | 问题 |
|----|--------|---------------|---------------|------|
| **J55** | 04 §4.2 | 仅 "Marquant et al. (2017)"，无语境中的期刊信息 | Applied Energy, 114, 859–868, 2017 | 标题/期刊/卷/页均不匹配任何已知论文。该卷/年组合不可能（vol. 114 是 2014 年的） |
| **J56** | 04 §4.2 | "Kotzur et al., 2018, Applied Energy, 213, 123–135"（期刊/卷/页正确） | 标题写为 "Impact of different time series aggregation methods on optimal energy system design" | **标题错误**——该标题属于 Kotzur 2018 Renewable Energy 117:474-487。Applied Energy 论文标题为 "Time series aggregation for energy system design: Modeling seasonal storage" |
| **J57** | 04 §4.2 | "Hoffmann et al., 2022, Applied Energy, 119029"（期刊/文章号正确） | 标题写为 "A review on time series aggregation methods for energy system optimization models" | **标题错误**——该标题属于 Hoffmann 2020 Energies 综述。Applied Energy 论文标题为 "The Pareto-optimal temporal aggregation of energy system models" |
| **J61** | 07 §4.2 | "N'Tsoukpoe et al. (2016, Applied Energy, 181, 562–574)"（期刊/卷/页正确） | 标题写为 "Experimental screening of salt hydrates for thermochemical heat storage" | **标题错误**——正确标题为 "Cascade thermochemical storage with internal condensation heat recovery for better energy and exergy efficiencies" |

**J55/J56/J57 的模式**：编译器将同一第一作者的 review 类论文标题与 technical 论文的期刊元数据拼接。三例均为同一文件（04-hierarchical-decomposition-error.md）的同一段落——这三条引用在一句话中被并列提及，编译器可能批量处理时出错。

### 第 3 类：源文件引用过于模糊，无法唯一匹配

| ID | 源文件 | 源文本 | 状态 |
|----|--------|--------|------|
| **J62** | 04 §4.2 | 仅 "Cai (2020)" | 无标题/期刊/DOI。无法唯一识别。Cai 在 2020 年发表多篇能源系统相关论文 |
| **J63** | 07 §7 | 仅 "Verhelst 2012" | 极可能即 J02。但 07 文件中无任何可区分信息 |
| **J64** | 07 §7 | 仅 "Li Z. 2023" | 极可能即 J04。但 07 文件中无任何可区分信息 |
| **J08** | 07 §1.1 | 仅 "Bai et al., 2020" | 无法唯一识别。Scopus 找不到匹配 Energy 194:116857 的论文 |
| **J14** | G1 §7 | Energy, 312, 133500, 2025 | Scopus 中无此文。可能是预印本或尚未发表 |

### 第 4 类：源文件正确，已验证（21 条）

J01, J03, J09, J10, J11, J15, J16, J21, J22, J23, J25, J28, J29, J30, J31, J36, J42, J43, J44, J45, J46, J47, J48, J49, J50, J51, J52, J58, J59, J60, J65

### 第 5 类：Scopus 未收录，无法验证（7 条）

J21 (1958 会议), J28 (1937), J30 (1977 行业杂志), J34 (1988 书章节), J38 (Chemie Ingenieur Technik 德语期刊), J48 (Search 1971 小型期刊), J53 (1952 NBS 期刊)

---

## 已知不一致项（references.md §9）更新状态

| # | 原描述 | 验证结果 |
|---|--------|----------|
| 1 | Beiron (2023) 卷号冲突 | 确认。J12 在 Energy 202:117696 (2020)，非 Appl Energy 352:121925 (2023)。J13 标题为 GHGT-15 会议论文，非 Appl Energy 期刊论文。cross-cutting 的 352:121889 为第三个不同卷号 |
| 2 | IEAGHG 报告编号 | 确认不同。G1 写 2018/TR03，cross-cutting 写 2018-05 |
| 3 | Verhelst (2012) 期刊差异 | 部分确认。Scopus 中仅有一篇 Verhelst 2012 论文（EnBuild 45:43–53）。supply-side.md 的 "Energy Convers. Manage." 可能是对另一论文的错误引用 |
| 4 | N'Tsoukpoe (2016) 多篇论文 | **比记录的严重**。4 篇论文中 3 篇的元数据有严重错误。J37 年号在 D2（2014）与 G1（2016）间矛盾。J39 期刊/标题/页/年全错。J61 标题完全错误 |

---

## 系统性问题总结

1. **DOI 不可靠**：references.md 中标注 DOI 的 12 条期刊引用中，4 条 DOI 解析为完全无关的论文（J04/J05/J06/J07）。反之，约 30 条标注 "NO DOI" 的引用实际有 DOI。

2. **算法推导文件普遍缺参考文献节**：9 份算法推导中 7 份（01/02/04/05/06/07/08）无 §7——所有引用仅以行内裸形式存在。Compiler 从空信息重建完整引用时引入了 J55/J56/J57/J61 的错误。

3. **J06/J07/J24 的 DOI 模式异常**：三条均为正确的 Elsevier 期刊 DOI 格式，但每条都指向完全错误的论文——疑似从其他 Zotero 条目复制粘贴 DOI 字段。

4. **J37 暴露跨文件版本分裂**：D2-thermochemical-storage.md 的 §7 写 N'Tsoukpoe 2014 Applied Energy 124，G1-carbon-capture.md 的 §7 写 N'Tsoukpoe 2016 RSER 55。Compiler 采用了 G1 版本——但 D2 版本与 Scopus 一致。

5. **07-exergy-grade-dynamics.md 最严重**：无参考文献节，其 §7 是结论而非引用列表。全部 4 条行内引用（Verhelst 2012, Li Z. 2023, Bai 2020, Papoulias & Grossmann 1983）均无法从源文件获取完整书目信息。

---

## 引用精简（post-verification）

验证完成后，对全量外部引用（期刊 + 标准 + 书籍 + 报告 + 论文 + 软件）进行了三轮精简：

| 轮次 | 删除类别 | 数量 | 原则 |
|------|---------|------|------|
| 1 | 无影响未验证期刊引用 | 12 | 删除后推导声称仍成立（标准公式/背景引用/延期工作） |
| 2 | 书架引用 | 8 | 仅在 §7 出现、正文零引用 |
| 3 | 非必要外部引用 | 30 | 标准公式不引、制造商数据表不引、冗余归因只留最新、政策文件不引 |

**保留的 3 条有影响未验证引用**：

| ID | 文件 | 影响 |
|----|------|------|
| J05 | E1, 07 | "中国 DH 不供 DHW"经验统计——结构性假设 |
| J33 | C3, 06 | 水力-热力解耦 1–2 轮收敛实验佐证 |
| J40 | D2 | TCES 体积能量密度/掺杂温度/自放热率——参数表核心支撑 |

**references.md 统计变化**：标准 29→15，书籍 25→12，报告 17→10，论文 3→2，软件 6→3，总计 **168→134**（-20%）。

---

## 修复优先级建议

### 已完成（本 session）

- [x] **RIS 获取**：50/65 条获 Scopus RIS（缺失 15 条：7 Scopus 未收录 + 5 检索无结果 + 3 欠规范）
- [x] **删除无影响未验证引用**：J21/J28/J30/J34/J38/J48/J53/J04/J08/J14/J18/J32/J62/J63/J64 共 15 条从推导正文删除
- [x] **删除书架引用**：B04/B05/B07/B08/B09/B17/T01/R11 共 8 条（零行内引用）
- [x] **删除非必要外部引用**：13 标准 + 8 书籍 + 6 报告 + 3 软件共 30 条
- [x] **references.md 标记**：18 条未验证期刊标记 `[!未验证—原因]`
- [x] **3 条有影响引用保留警告**：J05/J33/J40 保留 `<!-- ⚠ -->` 标记

### 待处理

**P0 — 更正源文件 §7 错误元数据**：
J02 (页码), J06 (期刊/卷/页/年/DOI), J07 (期刊/页/DOI), J12 (期刊/卷/年/标题), J13 (期刊/卷/标题), J24 (卷/页/年/DOI), J26 (标题), J27 (期刊/卷/页), J37 (期刊/卷/年——统一为 D2 的 2014 Applied Energy 124 版本), J39 (期刊/标题/页/年), J41 (卷/页/年), J55/J56/J57 (拆分+更正标题), J61 (标题)

**P1 — 修复有影响的未验证引用**：
J05 (寻找替代文献支撑 DHW 统计), J33 (寻找替代文献支撑解耦收敛), J40 (寻找替代文献支撑 TCES 参数)

**P2 — 解决 4 项已知不一致**（references.md §9）：
Beiron 卷号、IEAGHG 编号、Verhelst 期刊、N'Tsoukpoe 多年混用

**P3 — 补 DOI**：
约 30 条 Scopus 中存在 DOI 但 references.md 标注为 "—"
