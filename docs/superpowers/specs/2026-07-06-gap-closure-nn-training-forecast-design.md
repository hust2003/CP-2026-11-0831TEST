# 缺口闭合：NN 训练、时序交叉验证、长期需求预测、 TFT 归因

> 版本 1.2 · 2026-07-06 · 纯 LP + PyTorch，不引入新架构层（补充架构哲学、设计债务、对偶值归因对接、数据增强三层方案）
> 状态：设计定稿 — 待实施
> 负责人：TBD（数学 3 主导训练与归因，能源 7 配合数据接口与工程集成）

## 1. 背景与缺口分析

当前代码审计发现四类缺口，按**是否影响竞赛答辩核心叙事**分级：

### 1.1 有设计但为 stub（高优先级，影响 NN 模式可用性）

| 缺口 | 现有状态 | 影响 |
|------|---------|------|
| TFT 真实训练 | `train_tft()` 输出常数 ONNX（`Sprint 4: replace with real training`） | NN-MPC 模式不可用，仅 LP 模式运行 |
| ResMLP 真实训练 | `train_mpc_policy()` 同上 | 同上 |
| 时序交叉验证 | 设计文档有 6000/1500/1500 分割方案（推导 25 §6.2, 推导 26 §5），代码无实现 | 无法证明泛化性，过拟合风险无量化 |

### 1.2 完全未设计（中优先级，影响答辩完整性）

| 缺口 | 缺失层面 | 影响 |
|------|---------|------|
| 长期需求增长预测 | `data/` 和 `config/` 均无增长系数 | 评委问"未来 5 年负荷"时只能假设历史重演 |
| TFT attention 归因提取 | Control 层无线索引提取和传递 | TFT 的"可解释性"停留在架构图，无实证 |
| 数据缺失预处理 | `data/weather.py` 和 SCADA 接口无填补 | 答辩假设数据完整，被质疑时无法回答 |

### 1.3 不设计的关口

| 缺口 | 不设计理由 |
|------|-----------|
| MPC ↔ 上层规划反馈闭环 | 当前三层串行架构下单向信息流已够；加反馈需改动 API 路由，竞赛阶段收益低、风险高 |
| GNN 管网规划 | 规模（30 节点级）下精确图算法更快更准；GNN 引入黑箱与项目"LP 可解释"哲学冲突 |

### 1.4 架构哲学与约束（实施前必读）

本设计的所有方案必须与以下架构原则兼容：

**对偶值是核心可解释性机制**。`analysis/explain.py` 的 `explain_binding_constraints()` 被 solver、Pareto、API 路由、LLM 协驾直接消费。对偶值是 LP 和 NN 之间的语义桥梁——NN 加速推理，LP 提供对偶值作为"为什么这样决策"的证据。数学同学做可解释性时，**优先做对偶值归因，而非引入 SHAP/LIME**。

**"信任但验证"模式贯穿三层**：

| 层 | 快速路径 | 验证/修正 |
|---|---|---|
| 聚类 | k-medoids 选典型日 | `audit_aggregation_error` 多 K 对比 |
| 调度 | NN 推理 <15ms | Projection LP 修正 |
| 求解 | LP 直接解 | 对偶值 gap 报告 |

NN 不需要完美，只需要"足够好"，Projection LP 兜底。这降低了 NN 的训练压力——推导 26 第 7 节明确说"NN 的训练难度降低"。

**纯 LP 的双刃剑**：
- 优势：HiGHS 求解 30 节点 × 14 源 <20s，对偶值天然可解释，竞赛答辩能说"有数学最优性保证"
- 代价：CHP 启停成本只能用 L1 近似，管网非线性水力用分段线性化，储热分层用 SOS2
- 报告里需要**显式声明近似误差**（如 CHP 双层 LP 的 gap <1%），否则评委可能质疑"LP 的解物理上能实现吗"

**数据流单向串行，无反馈**：投资 LP → 运营 LP → MPC → 执行。MPC 的实际执行偏差不会回传给运营 LP 修正。当前架构下合理（运营 LP 用 3624h 全季数据已覆盖完整时序），但未来做"滚动规划"时需加反馈接口。

### 1.5 设计债务清单（已设计未实现）

| 设计文档 | 代码状态 | 本 spec 是否覆盖 |
|---------|---------|----------------|
| 推导 25：TFT 训练 6000/1500/1500 分割 | ❌ stub | ✅ §2.2 时序 CV |
| 推导 26：ResMLP 10000 样本 + 1000 测试集 | ❌ stub | ✅ §3.5 |
| 推导 03：elbow 法选 K | ❌ 无实现 | ❌ 不在本 spec 范围 |
| PLANNED.md：LMP 三分解 | ❌ 未实现 | ❌ 不在本 spec 范围 |
| INSIGHTS.md：Sobol' 灵敏度 | ❌ 未实现 | ❌ 不在本 spec 范围 |

总计约 10+ 个"已设计未实现"项。竞赛答辩时需谨慎：评委可能问"你们做了 X 吗"，如果 X 在推导文档里有但代码没实现，回答应是"设计已完成，实施计划中"，而非"已经做了"。

### 1.6 现有 CV 基础

唯一已实现的非 LP 交叉验证是**空间分区一致性**：`forge/diagnostics.py:cross_validate_leiden()` 用 ARI（Adjusted Rand Index）检验 OPTICS 空间聚类与 Leiden 社区检测的一致性。这是分区方法间的交叉验证，不是 ML 模型的泛化验证。

意义：项目在空间维度有"多方法交叉验证"的思维，但时间维度（NN 泛化）缺失。数学同学做时序 CV 时，可以类比这个空间 CV 的思路——用多种方法的一致性来增强信心。

## 2. 方案选择

### 2.1 TFT 训练方案

**候选路径**

| 路径 | 数据需求 | 实现量 | 训练时间（估） | 竞赛可行性 |
|------|---------|--------|-------------|----------|
| A. 真实 SCADA 历史数据 | ≥2 年逐时负荷 + 天气 | 大（数据管道 + 清洗） | 2–4 h | 数据获取瓶颈 |
| **B. 物理合成数据（本设计）** | 1R1C + TMY + 扰动 | 中（LP 生成标签） | 10–15 min | ✅ 立即可做 |
| C. 公开数据集预训练 + 微调 | 需找到城镇级供热数据集 | 大 | 不确定 | 数据集不匹配风险高 |

**选择路径 B**。理由：

1. **与现有架构一致**：推导 26 第 9 节明确"训练数据由 LP 离线一次性生成——10,000 个 (state, optimal_dispatch) 对"。路径 B 是文档方案的直接实现。
2. **可解释**：合成数据分布已知，答辩时可以说"训练数据覆盖状态空间的 X%，由 LP 最优解作为 ground truth"——有理论支撑。
3. **可复现**：生成过程确定性（LP 求解），不同机器结果一致。

**TFT 训练数据生成流程**

```
┌──────────────────────────────────────────────────────────┐
│  Stage 1: 状态空间采样（~10 000 条）                        │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ for k in 1..10000:                                    │ │
│  │   随机初始状态 SOC ~ U(0, SOC_max)                     │ │
│  │   随机日历 hour ∈ [0,23], weekday ∈ [0,6], holiday    │ │
│  │   随机天气窗口：历史 3 年 TMY 中采样 72h 序列 + 高斯扰动  │ │
│  │   → 构造 72h 输入向量 (load, temp, hour, weekday, ...) │ │
│  └──────────────────────────────────────────────────────┘ │
│                          ↓                                  │
│  Stage 2: LP 标签生成                                     │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ 取 48h 真实需求（从同一采样窗口的未来 48h）              │ │
│  │ 求解简化 MPC LP：min cost s.t. 热平衡+舒适              │ │
│  │ → 记录 (state_72h, optimal_dispatch_48h) 对            │ │
│  └──────────────────────────────────────────────────────┘ │
│                          ↓                                  │
│  Stage 3: TFT 训练                                        │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ Pinball loss（P10/P50/P90 分位数）                      │ │
│  │ AdamW, lr=1e-3, cosine annealing                      │ │
│  │ 时序 CV（见 §2.2）：滚动窗口 expanding/(sliding)        │ │
│  │ → 导出 ONNX fp16                                        │ │
│  └──────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────┘
```

### 2.2 时序交叉验证方案

**关键约束**：时序数据不能用随机 k-fold（违反时序依赖，训练集可能用到测试集之后的数据）。

| 方案 | 适用性 | 计算量 | 本设计选择 |
|------|--------|--------|----------|
| 随机 k-fold | ❌ 泄露未来信息 | — | 拒绝 |
| 固定 hold-out（70/15/15） | ✅ 简单 | 1× | 保底方案 |
| **扩展窗口（Expanding Window）** | ✅ 最大化训练数据 | 5–7× | **主方案** |
| 滑动窗口（Sliding Window） | ✅ 适应非平稳 | 5–7× | 对比参考 |

**扩展窗口 CV 参数**（对应推导 25 §6.2）：

```
年份：2021（训练 fold 1）→ 验证 2022
年份：2021+2022（训练 fold 2）→ 验证 2023
年份：2021+2022+2023（训练 fold 3）→ 测试 hold-out
```

如果是合成数据（3 年 TMY），用年份做 CV 天然对应不同气象年，有物理意义。

**验证指标**

| 指标 | 定义 | 目标 |
|------|------|------|
| Pinball Loss（P50） | 分位数损失 | 比 persistence baseline 低 >20% |
| Coverage（P10–P90） | 真实值落入 P10–P90 区间的比例 | 75–85%（理想 80%）|
| Calibration | 预测区间无系统偏置 | P10 实际覆盖率 ≈10%，P90 ≈90% |
| Generalization gap | val_loss − train_loss | <15% |

### 2.3 长期需求增长预测

**方案：config 驱动的增长系数（零架构改动）**

在 `contracts/scenario.py · ScenarioConfig` 新增：

```python
annual_demand_growth_pct: float = 0.0  # 年负荷增长率，默认 0（历史重演）
target_year: int = 2023  # 规划目标年
base_year: int = 2023    # 历史数据基准年
```

运行时乘法修正（在 `data/demand.py` 层）：

```python
growth_factor = (1 + annual_demand_growth_pct) ** (target_year - base_year)
demand_scaled = demand_raw * growth_factor
```

扩展方式（如需更精细）：

| 层级 | 方式 | 需求 |
|------|------|------|
| 简单 | 全局单一增长率 | `config` 新增 2 字段 |
| 中等 | 按分区不同增长率 | `ZoneParams` 新增 1 字段 |
| 复杂 | 建筑存量 bottom-up 模型 | 独立模块，需人口/面积/节能政策数据 |

本设计选择**简单方案**，理由：
- 竞赛答辩能说清假设即可（"假设年均增长 1.5%，基于 XX 市十四五规划"）
- 复杂模型需要数据支撑，数据获取不确定时避免引入无证据参数

### 2.4 TFT Attention 归因提取

**目标**：提取 VSN 和 attention 权重，传递给前端可视化或 LLM 协驾。

**实现位置**：训练时归因离线执行，不阻塞推理路径。

提取的注意力权重矩阵在不同时间尺度上解码出物理规律：短期变化（1–6 小时）反映日内温度波动的影响，中期（24–72 小时）捕捉天气系统的持续作用，而长期季节性变化和用户日历行为分别编码在年度模式和工作日/节假日差异中。

## 3. TFT 训练算法设计

### 3.1 数据生成

**输入状态向量**（长度 L=72）：

| 索引 | 特征 | 来源 | 归一化 |
|------|------|------|--------|
| t−72..t−1 | 逐时热负荷 [MWh] | 1R1C 正算 + 技术经济.json 的源出力分配 | μ/σ from training set |
| t−72..t−1 | 室外温度 [°C] | TMY 天气文件 | (T − μ_T) / σ_T |
| t−72..t−1 | 太阳辐射 [W/m²] | TMY GHI | /1000 |
| t−72..t−1 | 小时编码 | hour % 24 → sin/cos | — |

**输出目标向量**（长度 H=48 × 3 分位数 = 144）：

P10[t+1..t+48], P50[t+1..t+48], P90[t+1..t+48]

### 3.2 数据增强

推导 26 已指定"历史三年 48h 窗口 + 高斯扰动"。本设计扩展为**三层增强**，覆盖气象、建筑、行为三类不确定性。

**Layer 1：气象扰动**（覆盖气象多样性）

| 方法 | 参数 | 采样 |
|------|------|------|
| 温度 Jittering | $\epsilon_T \sim \mathcal{N}(0, 1.5\text{°C})$ | 每样本 |
| GHI 比例缩放 | $\alpha_{\text{GHI}} \sim \mathcal{U}(0.85, 1.15)$ | 每样本 |
| 天气窗口时间偏移 | $\Delta t \sim \{-24, 0, +24\}$h | 每样本独立 |

理由：$\pm 1.5$°C 近似年际气象波动标准差；$\pm 15\%$ GHI 覆盖云量变化；$\pm 24$h 偏移模拟寒潮提前/延后。

**Layer 2：建筑参数扰动**（覆盖建筑不确定性）

| 参数 | 扰动范围 | 分布 |
|------|---------|------|
| 墙体 U 值 | ±15% | $\mathcal{U}(0.85, 1.15)$ |
| 热容 | ±10% | $\mathcal{U}(0.90, 1.10)$ |
| 窗墙比 | ±5% | $\mathcal{U}(0.95, 1.05)$ |

理由：建筑实际参数与设计值偏差通常在 10–20%；扰动后重新跑 1R1C 正算得到新需求曲线。此层**只影响输入特征**，不影响标签（标签由 LP 在标称参数下求解）。

**Layer 3：行为模式扰动**（覆盖使用习惯）

| 方法 | 参数 |
|------|------|
| 作息曲线平移 | $\Delta h \sim \{-2, -1, 0, +1, +2\}$h |
| 夜间回退温度 | $\pm 1$°C |
| 部分负荷缩放（周末/节假日） | $\mathcal{U}(0.8, 1.0)$ |

理由：不同用户作息相差 1–2h；夜间 setpoint 调整是常见节能行为。

**禁用方法**（与供热物理冲突）：

| 方法 | 禁用理由 |
|------|---------|
| 时间反转（$t \to T-t$） | 供热负荷有因果方向（室外温度 → 室内需求），反转会破坏物理 |
| 随机打乱时序 | TFT 依赖位置编码学习周期，打乱后 attention 失效 |
| 极端天气外推（$\pm 10$°C） | 生成不存在于任何气象年的场景，标签无意义

**增强流水线实现**

```python
def augment_sample(
    encoder_cont: np.ndarray,   # shape (72, n_features)
    layer: int = 3,             # 启用哪几层
    rng: np.random.Generator = ...,
) -> np.ndarray:
    """对单样本做随机增强。输出 shape 不变。

    Layer 1: 对温度/GHI 列加噪声
    Layer 2: [无操作——建筑参数扰动在数据生成阶段已固化到 1R1C 输出]
    Layer 3: 对负荷列施加作息缩和平移
    """
```

**Layer 1 和 Layer 3** 在线增强（训练时随机采样，无限多样性）；**Layer 2** 离线增强（数据生成阶段对每个建筑参数组合生成独立样本，固化到 dataset 中）。

**增强后样本量估算**：

| 阶段 | 样本数 |
|------|--------|
| LP 生成的基础样本 | 10 000 |
| Layer 2 离线膨胀（每种 3 参数组合） | ×3 → 30 000 |
| Layer 1+3 在线膨胀（每 epoch 随机） | ×∞（不占存储）|

### 3.3 损失函数

多分位 pinball loss：

$$L = \sum_{q \in \{0.1, 0.5, 0.9\}} \sum_{h=1}^{48} \rho_q\left(y_{t+h} - \hat{y}^{(q)}_{t+h}\right)$$

其中 $\rho_q(u) = q \cdot u^+ + (1-q) \cdot u^-$。

解码阶段对 P50 施加**分位数交叉惩罚**（防止 P10 > P50 > P90 顺序颠倒）：

$$L_{\text{total}} = L_{\text{pinball}} + \lambda_{\text{cross}} \sum_{h} \left[ \max(0, \hat{y}^{(0.1)} - \hat{y}^{(0.5)}) + \max(0, \hat{y}^{(0.5)} - \hat{y}^{(0.9)}) \right]$$

### 3.4 训练配置

| 参数 | 值 | 理由 |
|------|---|------|
| 架构 | 4 heads, 4 layers, hidden=256 | 与现有推导文档一致 |
| 样本量 | 10 000 | 推导 26 论证的分段线性覆盖 |
| Epochs | 500 + early stopping patience=50 | 防止过拟合 |
| Batch size | 256 | GPU 显存与收敛速度折中 |
| 优化器 | AdamW, weight_decay=1e-4 | 标准配置 |
| 学习率 | 1e-3 → cosine → 1e-5 | 推导 26 §7 指定 |
| 验证频率 | 每 epoch 结束 | 监控泛化 gap |

### 3.5 ONNX 导出契约

```python
torch.onnx.export(
    model,
    dummy_input,
    "models/load_forecast.onnx",
    input_names=["encoder_cont", "decoder_cont", "static_categoricals"],
    output_names=["q10", "q50", "q90"],
    dynamic_axes={"encoder_cont": {0: "batch"}, ...},
    opset_version=17,
)
```

ONNX metadata 附训练统计（调用方用于归一化）：

```python
metadata = {
    "encoder_mean": encoder_mean.tolist(),
    "encoder_std": encoder_std.tolist(),
    "training_samples": 10000,
    "final_val_loss": 0.023,
    "coverage_p10_p90": 0.81,  # 从 CV 得出
}
```

### 3.6 ResMLP 训练设计

与推导 26 一致，补充 CV 环节：

| 项 | 值 |
|---|---|
| 样本量 | 10 000 (state, optimal_dispatch) 对 |
| CV | 扩展窗口 3-fold（或固定 9000/1000 如果 LP 生成速度允许）|
| 测试集用途 | 最终泛化评估，不调参 |
| 损失 | MSE + 增广 Lagrangian 约束惩罚（$\lambda_{\text{bal}}=1.0$, $\lambda_{\text{soc}}=0.5$）|
| 泛化目标 | val_MSE − train_MSE < 15% |
| 最优性 gap | ResMLP 输出经 Projection LP 后与完整 LP 解的差距 <2% |

## 4. 代码架构

### 4.1 修改点清单

| 文件 | 修改类型 | 行数（估） | 优先级 |
|------|---------|---------:|------|
| `thermanexus/control/forecast.py` | 实现真训练（替换 stub） | ~200 | P0 |
| `thermanexus/control/train.py` | 实现真训练（替换 stub） | ~200 | P0 |
| `thermanexus/control/attribution.py` | **新建** TFT 归因提取 | ~100 | P1 |
| `thermanexus/control/cv.py` | **新建** 时序交叉验证框架 | ~120 | P0 |
| `contracts/scenario.py` | 增长系数字段 | ~5 | P1 |
| `data/demand.py` | 增长修正乘法 | ~15 | P1 |
| `data/quality.py` | **新建** 缺失检测与填补 | ~80 | P2 |
| `tests/control/test_cv.py` | 新建时序 CV 测试 | ~60 | P0 |
| `tests/control/test_attribution.py` | 新建归因测试 | ~50 | P1 |
| **总计** | — | **~830** | — |

### 4.2 `control/cv.py` 接口约定

```python
def temporal_cross_val(
    model_fn: Callable,          # 构造新 model 的工厂函数
    data: Tuple[np.ndarray, ...],# (encoder_cont, decoder_cont, targets)
    n_folds: int = 3,
    strategy: Literal["expanding", "sliding"] = "expanding",
    min_train_size: int = 2000,
    metric_fn: Callable = pinball_loss,
) -> CVReport:
    """时序交叉验证——严格按时间顺序切分，训练集永远在测试集之前。

    Returns
    -------
    CVReport
        train_loss_per_fold : list[float]
        val_loss_per_fold   : list[float]
        generalization_gap  : float  # mean(val - train) / mean(train)
        coverage_per_fold   : dict[float, float]  # {0.1: 0.12, 0.5:..., 0.9:...}
    """

@dataclass
class CVReport:
    train_loss_per_fold: list[float]
    val_loss_per_fold: list[float]
    @property
    def generalization_gap(self) -> float: ...
```

### 4.3 `control/attribution.py` 接口约定

```python
@dataclass
class TFTAttribution:
    """TFT 单步推理的归因结果。"""
    vsn_weights: np.ndarray          # shape (n_features,) — 特征重要性
    attention_weights: np.ndarray    # shape (n_heads, target_len, src_len)
    temporal_importance: np.ndarray  # shape (src_len,) — 逐时间步重要性（跨 head 平均）

def extract_attribution(
    onnx_path: str,
    encoder_input: np.ndarray,   # shape (1, 72, n_features)
    decoder_input: np.ndarray,   # shape (1, 48, n_features)
) -> TFTAttribution:
    """离线归因提取——不用于推理路径。

    通过 ONNX 中间输出（需修改 export 使 VSN / attention 为 graph output）
    或 PyTorch model hook（训练脚本内调用，与 onnx export 前 model 共用）。
    """
```

### 4.4 `contracts/scenario.py` 新增字段

```python
class ScenarioConfig(BaseModel):
    # ... existing ...
    annual_demand_growth_pct: float = Field(
        default=0.0, ge=-0.05, le=0.10,
        description="年负荷增长率；target_year 的负荷 = base_year × (1+g)^Δy"
    )
    demand_base_year: int = Field(default=2023, ge=2000, le=2035)
    demand_target_year: int = Field(default=2023, ge=2023, le=2050)
```

### 4.5 `data/quality.py` 接口约定

```python
def detect_missing(data: np.ndarray, max_gap_h: int = 3) -> GapReport:
    """检测一维时序中的缺失段。

    返回缺失位置、长度、是否超过可填补阈值。
    """

def fill_gaps(
    data: np.ndarray,
    method: Literal["linear", "forward_fill", "seasonal"] = "linear",
    max_gap_h: int = 3,
) -> Tuple[np.ndarray, GapReport]:
    """填补缺失——线性插值 / 前值填充 / 同期历史均值。

    超过 max_gap_h 的段不填补（标记为 NaN），调用方需决定是否跳过。
    """
```

## 5. 实现顺序（建议 Sprint 节奏）

### Sprint A（1 周，P0，解锁 NN 模式）

| 天 | 任务 | 产出 |
|---|------|------|
| D1–D2 | `control/cv.py` 时序 CV 框架 + 测试 | `TemporalCrossVal` 可用 |
| D3–D5 | `control/forecast.py` 真训练（替换 stub） | `train_tft()` 输出可用 ONNX |
| D6–D7 | `control/train.py` 真训练（替换 stub） | `train_mpc_policy()` 输出可用 ONNX |
| D7 | 端到端测试：LP → TFT 训练 → ONNX 推理 → `LoadForecasterTFT.predict()` 输出合理分位数 | NN-MPC 模式可用 |

### Sprint B（3 天，P1，补长期预测 + 归因）

| 天 | 任务 | 产出 |
|---|------|------|
| D1 | `contracts/scenario.py` 增长字段 + `data/demand.py` 乘法修正 | config 可表达"2030 年负荷" |
| D2–D3 | `control/attribution.py` 归因提取 + 归因 JSON 后端 API | 前端可展示 VSN + attention |

### Sprint C（2 天，P2，数据质量）

| 天 | 任务 | 产出 |
|---|------|------|
| D1–D2 | `data/quality.py` 检测与填补 + `load_weather()` 接入 | 合成数据也有抗缺失能力 |

## 6. 风险与降级

| 风险 | 概率 | 降级方案 |
|------|------|---------|
| 训练时间超预期（LP 生成 10000 样本太慢） | 中 | 降低样本量至 3000，LP 部分用简单分配代替完整 MPC LP |
| TFT 收敛差（合成数据过于线性，NN 学不到非线性） | 中 | 增大数据多样性（不同 TMY + 多种扰动）；或降为 P50-only 分位数 |
| 归因提取增加 ONNX 复杂度 | 低 | 归因仅在离线训练脚本内执行，不修改 ONNX 推理 graph |
| GPU 不可用 | 中 | CPU 训练（~30 min），或降 epochs 至 200 + 早停 |

## 7. 与数学团队对接点

| 数学同学任务 | 对应文件 | 对接人 | 优先级 |
|-------------|---------|--------|------|
| TFT 训练超参与 loss 设计 | `control/forecast.py`, `control/cv.py` | 数学 | P0 |
| ResMLP 约束惩罚权重调参 | `control/train.py`, `control/cv.py` | 数学 | P0 |
| TFT 归因（attention/VSN）方法论 | `control/attribution.py` | 数学 | P1 |
| 时序 CV 方案形式化证明 | `control/cv.py` 数学注释 | 数学 | P0 |
| 对偶值归因方法论（与 NN 归因统一框架） | `analysis/explain.py` 扩展 | 数学 | P1 |
| 数据接口（config → CV split）| `contracts/scenario.py` | 能源 | P0 |
| 工程集成（训练脚本，ONNX 验证）| `scripts/` 新训练入口 | 能源 | P0 |

**数学同学应理解的项目哲学**：
1. 对偶值是核心可解释性机制，NN 归因是补充而非替代
2. NN 不需要完美——Projection LP 兜底，训练目标 gap <2% 即可
3. 时序 CV 不能用随机 k-fold，必须尊重时序依赖（扩展窗口优先）
4. 设计文档（推导 25/26）是 spec，实施时不要重新设计，按文档落地

## 8. 参考文档

| 文档 | 衔接点 |
|------|--------|
| `docs/derivations/algorithm/25-tft-load-forecasting.md` | TFT 架构、训练配置 |
| `docs/derivations/algorithm/26-resmlp-mpc-policy.md` | ResMLP 训练数据策略、验证规则 |
| `docs/superpowers/specs/2026-06-19-control-design.md` | MLP/NN 训练总纲 |
| `thermanexus/control/CLAUDE.md` | 训练块训练—验证块契约 |

---

*本设计用于 Sprint 7+ 实施参考，支撑 NN-MPC 闭环与竞赛"可解释性+泛化性"答辩证据。*
