# ThermaNexusML — 设计思路

**日期**: 2026-07-10
**状态**: 概念设计阶段

## 1. 定位

当前项目中的 NN 组件（TFT 负荷预测、ResMLP MPC）以"加速 LP 求解"为定位，嵌入在 `thermanexus/control/` 和 `thermanexus/forge/` 内部。但最新文献趋势表明，ML 在供热优化中的作用已远超加速器角色：

- **GNN 代理模型**替代物理仿真引擎（Boghetti 2026, Li 2025）
- **DRTO 在线学习**在预测不确定性下优于离线规划（Tijani 2026）
- **ML+优化混合**被 Fraunhofer IEE 和天津大学列为未来方向（Lottis 2025, Zhao 2026）

将 ML 能力提升为一等公民，独立为 `thermanexus_ml/` 包，不是替换 LP，而是让两者形成对称的"双核"架构。每个核心任务都可以有 LP 后端和 ML 后端，运行时按场景特征自动选择。

## 2. 架构：双核可切换

```
thermanexus/                          thermanexus_ml/
├── optimization/  (LP 核)            ├── forecasting/    (负荷预测)
├── control/       (MPC LP 回退)      ├── surrogate/     (物理代理)
├── physics/       (代数物理模型)      ├── policy/        (策略网络)
└── data/                              ├── calibration/   (参数标定)
                                       ├── uncertainty/   (不确定性量化)
                                       └── backend/       (可切换计算后端)
```

每个 `thermanexus_ml/` 子包通过 `contracts/` 中定义的接口与 `thermanexus/` 交换数据，与 `thermasim/` 同级但独立。

**决策逻辑**：
```
if 场景特征 == "小规模离散决策（场景2）":
    投资层 → MILP-lite (thermanexus)
elif 场景特征 == "大数据充足":
    负荷预测 → TFT/Informer (thermanexus_ml)
else:
    负荷预测 → DemandSource ABC (thermanexus)
```

## 3. 算法矩阵

### 3.1 负荷预测 (`forecasting/`)

| 算法 | 适用场景 | 优势 | 来源 |
|------|---------|------|------|
| TFT (Temporal Fusion Transformer) | 多变量、多步预测 | 可解释注意力、分位数输出 | 已有 |
| Informer | 长序列 (8760h) | 稀疏注意力 O(N log N) | 文献 |
| GAN 数据增强 + LSTM-Prophet | 数据稀缺 | 小样本泛化 | Zheng 2026 |
| BO-Attention-LSTM | 需要自动调参 | Bayesian 超参优化 | Zhao 2026 |
| XGBoost baseline | 快速 benchmark | 训练极快、可解释 | Tijani 2026 |

### 3.2 物理代理 (`surrogate/`)

| 算法 | 替代目标 | 加速比 | 来源 |
|------|---------|--------|------|
| GNN 水力代理 | 管网水力求解器 | 85× (Boghetti 2026) | 文献 |
| Physics-Guided GNO | 管网热力+水力 | 25-40% 预测误差降 (Li 2025) | 文献 |
| ResMLP 热力代理 | 管段热力瞬态 | 已有（可做 benchmark）| 已有 |
| PI-LSTM (Physics-Informed) | 温度场预测 | 物理损失约束 | 文献 |

**实现路径**：
1. 用 `thermasim` 代数/数值模型生成训练数据（管段长度/直径/负荷 → 流量/压力/温度）
2. 训练 GNN 代理模型
3. 在 MPC 推理中：GNN 推理 <1ms → Projection LP 校验可行性 → 不可行则回退 LP

### 3.3 策略网络 (`policy/`)

| 算法 | 适用场景 | 说明 |
|------|---------|------|
| ResMLP | 快速策略推理 | 已有，从 LP 最优解做模仿学习 |
| cvxpylayers (可微优化) | 端到端训练 | 预测+优化联合训练，NN 直接针对决策质量优化 |
| SAC (Soft Actor-Critic) | 探索性决策 | 离线 RL，学调度策略 |
| Decision Transformer | 序列决策 | 将调度视为序列预测问题 |

**可微优化层（cvxpylayers）的实现可行性**：
- 需要将投资 LP 从 Pyomo 语法重写为 CVXPY 语法
- CVXPY 支持 HiGHS → 理论上兼容
- 初赛阶段可声明"架构支持，决赛完成端到端训练"
- 这是 2020–2025 年 ML+Optimization 交叉领域最热方向

### 3.4 参数标定 (`calibration/`)

| 算法 | 目标 | 来源 |
|------|------|------|
| APSO (自适应 PSO) | 水力阻力在线辨识 | Zheng 2024 (44引) |
| Ensemble Kalman Filter | 模型参数+状态联合估计 | 文献 |
| SSA-BP (奇异谱分析+BP) | 热负荷预测残差校正 | Zheng 2024 |
| Bayesian Inference (MCMC) | 不确定性参数标定 | 文献 |

### 3.5 不确定性量化 (`uncertainty/`)

| 算法 | 目标 | 说明 |
|------|------|------|
| Wasserstein DRO | 投资 LP 鲁棒化 | 对抗最坏分布，仍是 LP |
| Conformal Prediction | 负荷预测置信区间 | 无分布假设，仅需校准集 |
| Monte Carlo Dropout | NN 推理不确定性 | 最简单的不确定性估计 |
| Deep Ensemble | 多模型集成不确定性 | 多网络独立训练取方差 |

### 3.6 计算后端 (`backend/`)

支持多个推理后端切换，统一 API，按场景选择：

| 后端 | 适用 | 优势 |
|------|------|------|
| ONNX Runtime | CPU 推理 | 已有 |
| PyTorch + CUDA | GPU 训练/推理 | 训练用 |
| CoreML / TensorRT | 边缘部署 | 低功耗 |
| OpenVINO | Intel CPU | 国产化友好 |

## 4. 与现有架构的关系

```
contracts/
  └── ml_types.py  ← 新增: 预测结果、代理模型输入/输出、不确定性区间等 Pydantic schemas

thermasim/
  └── (不变) 物理仿真引擎, 为 thermanexus_ml/surrogate 提供训练数据

thermanexus/
  ├── optimization/  ← 可调用 thermanexus_ml/forecasting 的预测结果
  ├── control/       ← 可切换: LP 后端 or NN 后端 (thermanexus_ml/policy)
  └── (其他不变)

thermanexus_ml/     ← 新增包
  ├── forecasting/
  ├── surrogate/
  ├── policy/
  ├── calibration/
  ├── uncertainty/
  └── backend/
```

**依赖规则**：
- `thermanexus_ml/` 依赖 `contracts/`（零循环依赖）
- `thermanexus_ml/` 不依赖 `thermanexus/`（ML 核心独立）
- `thermanexus_ml/` 可依赖 `thermasim/` 获取训练数据
- `thermanexus/control/` 可选导入 `thermanexus_ml.policy`（如果可用 → NN 推理；不可用 → LP 回退）

## 5. 对比赛报告的叙事价值

在报告中这样定位 `thermanexus_ml`：

> "ThermaNexus 的双核架构——一个基于数学规划（LP/NN 安全网），一个基于机器学习（GNN 代理/可微优化层）——反映了我们对供热优化问题的核心认识：在充裕数据和已知物理下，ML 提供速度；在稀疏数据和严格约束下，LP 提供精度和可靠性。双核之间的自动切换（§2.6）确保了三个场景下始终选择最合适的求解范式。"

**具体可写的创新点**：
1. **可微优化层**: "NN 训练目标从 MSE 改为下游决策成本 — 这是 Fraunhofer IEE 和天津大学同期论文都建议但尚未实现的方向"
2. **GNN 代理 + Projection LP 双模**: "Boghetti 的 GNN 代理(85×)提供速度，Projection LP 提供可行性保证 — 两者结合是文献中首次"
3. **多后端自适应**: 不只是模型参数切换，是算法范式切换

## 6. 实施优先级

| 阶段 | 内容 | 工作量 |
|------|------|--------|
| 初赛前（框架声明） | 接口定义(contracts/ml_types.py) + 包骨架 + 报告中写 §2.6 双核架构 | 1人×3天 |
| 初赛前（最小实现） | XGBoost baseline 预测 + ONNX 后端切换演示 | 1人×1周 |
| 决赛（核心） | GNN 水力代理训练 + 可微优化层原型 | 2人×3周 |
| 决赛（增强） | APSO 参数标定 + Conformal Prediction 不确定性 | 2人×2周 |
