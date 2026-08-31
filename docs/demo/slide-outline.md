# 答辩 PPT 大纲

> 对齐 `docs/design/report-strategy.md` §6 五步叙事链（可靠性不降 → 成本降低 → 工程可落地）。
> 每页标注：配图资产（文件/数据源）与讲稿要点。建议 12–14 页，15 分钟。

## 1. 封面
- 标题：**ThermaNexus —— 城镇供热源网荷储自适应规划寻优平台**
- 副题：Challenge Cup 2026 · CABR"揭榜挂帅"低碳改造赛题
- 配图：平台首页截图（`localhost:3000` 准备 Tab）

## 2. 痛点与解题思路（1 页）
- 传统峰值设计法：按最不利小时定容 ×1.15 安全系数 → 峰值小时占比极低 → **10–30% 冗余装机**
- 我们的答案：分层递阶优化——离散决策预处理（forge）+ 连续 LP 寻优（optimization）
- 配图：峰值设计 vs 负荷持续曲线示意图（LoadDurationChart 数据）

## 3. 系统架构（1–2 页）
- 数据流：composer（城市合成）→ 场景 JSON → FastAPI → HiGHS LP → 前端可视化
- 三层架构图 + 包依赖图（`scripts/depgraph.py` 产出）
- 关键点：纯 LP + SOS2 无 MILP；13 共享约束工厂；两阶段分解（投资典型日 → 运行全季）

## 4. 技术叙事第一步：基准对比（1 页）
- **西安实测：协同优化 410.3 亿元 vs 峰值设计 464.2 亿元，节省 11.61%**
- 配图：Benchmark 对比卡（`data/derived/peak_design_comparison.json`，前端 PreparePanel 已内嵌）
- 讲稿：不是"我们比传统方法聪明"，而是"传统方法能做到的我们都能做，且更省"

## 5. 技术叙事第二步：协同优化机制（1 页）
- 两阶段分解：投资 LP（12 典型日 × 24h = 288h）→ 运行 LP（全季 3624h 校核）
- 目标函数季节缩放（cluster_weights × 供暖季天数）——运行成本不再被低估 75 倍
- 配图：投资 LP 容量配置（CapacityChart）

## 6. 技术叙事第三步：极寒日验证（1 页）★ 最重要的一张图
- 先证明可靠性不降：极寒日调度全覆盖、舒适度越限小时数 ~0
- 配图：前端校验 Tab（ComparisonChart LP vs 仿真 + comfort 卡）
- 讲稿：供热是民生基础设施，**安全优先于经济性**——这张图先消除工程疑虑

## 7. 技术叙事第四步：Benchmark 雷达（1 页）
- 五维对比：投资 / 碳排 / 峰值容量 / 新能源消纳 / 可靠性
- 配图：RadarChart（数据：`data/derived/zone_comparison.json` + peak_design_comparison）
- 讲稿：不是牺牲安全换经济，而是在安全边界内减少系统冗余

## 8. 技术叙事第五步：工程候选方案（1–2 页）
- Pareto 前沿 + ε 交互截图（前端方案 Tab）
- 低碳端（21.1万t，可再生 80%，纯气+生物质）→ 成本端（174.4万t，煤 270MW）
- 讲稿：评委可以亲手拖 ε 滑块看**减碳边际成本曲线**；每个点都是可落地的容量配置

## 9. 技术细节支撑（1–2 页，视时长）
- 纯 LP 全局最优保证 + 可解释性（对 GA/PSO 质疑的回应）
- 离散/连续边界：Steiner MILP 预处理 + 连续 LP（对"为什么不用 MILP 一把梭"的回应）
- 水力一次后验：LP 内 SOS2 管径决策 + Hardy-Cross 环网平差验证（前端后验红绿截图，单帧非动画）

## 10. 演示环节（占位）
- 2 页截图 + 现场 Live Demo（按 `demo-script.md`）
- 主屏截图：Pareto ε 滑块 + 技术组合饼图
- 副屏截图：水力后验红绿对照（逐管流速/压降/回温，单帧）

## 11. 团队与分工（1 页）
- 10 人（能源 7 + 数学 3）；技术栈表（FastAPI + Next.js 16 + HiGHS + deck.gl）

## 12. 展望与后续（1 页）
- ThermaSim 压力测试服务接入（压力测试按钮解锁）
- NN 加速 MPC（ONNX 推理 <15ms，LP 回退 <0.5s）
- 多城市三场景扩展（已完成 7 城 compose）

---

## 每页配图资产索引

| 页 | 资产 | 位置 |
|----|------|------|
| 2 | 负荷持续曲线 | `frontend/components/charts/LoadDurationChart.tsx`（数据：/optimize demand） |
| 3 | 依赖图 | `scripts/depgraph.py` 输出 |
| 4 | benchmark 卡 | `data/derived/peak_design_comparison.json` |
| 5 | 容量配置 | `frontend/components/charts/CapacityChart.tsx` |
| 6 | LP vs 仿真 | 前端校验 Tab（/validate 数据） |
| 7 | 雷达图 | `data/derived/zone_comparison.json`（需生成 RadarChart，见 chart-checklist） |
| 8 | Pareto 截图 | 前端方案 Tab（/pareto 数据） |
| 9 | 水力后验截图 | 前端拓扑 Tab（/hydraulic 一次后验红绿） |
