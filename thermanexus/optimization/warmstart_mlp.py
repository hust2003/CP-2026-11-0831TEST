"""热启动 MLP——预测 BCD 初始解以加速收敛。

使用简单 MLP 从需求特征预测各层初始出力分配，为块坐标下降
（coupling.py）提供高质量初始解，减少 BCD 迭代次数。

架构：

1. **特征提取**：将 [T, Z] 需求矩阵压缩为低维特征向量
   （逐区统计量：均值/峰值/方差/最小值 + 温度特征）。
2. **MLP 回归器**：3 层 MLP（hidden=64），从特征预测各层
   各 zone 的平均出力 [MW]。
3. **BCD 注入**：将预测值写入超图模型的 coupling variable
   初始值，使 BCD 从接近最优的点起步。

训练数据：从历史 BCD 求解结果或 LP 最优解采集。
无训练数据时 gracefully degrade——返回 None，BCD 使用默认初始化。

References
----------
algorithm/05 —— 最优基分段常数性质 + VC 维
algorithm/21 —— 块坐标下降（coupling.py）
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyomo.environ as pyo

from contracts import Config, ModelInput

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Feature extraction
# ---------------------------------------------------------------------------

def extract_demand_features(
    model_input: ModelInput,
    n_features: int = 12,
) -> np.ndarray:
    """从 ModelInput 提取需求特征向量。

    特征包括：
    - 逐区需求统计量（4 个 × Z）：均值、峰值、方差、最小值
    - 逐区室外温度统计量（2 个 × Z）：均值、最小值
    - 全局交叉特征（4 个）：总峰值需求、峰值时刻、需求波动系数

    Parameters
    ----------
    model_input : ModelInput
        全系统数据注入。
    n_features : int
        期望特征维度（用于 padding/truncation）。

    Returns
    -------
    np.ndarray, shape [n_features]
        特征向量。
    """
    demand = model_input.demand  # [T, Z]
    n_t, n_z = demand.shape

    features: list[float] = []

    # 逐区需求统计量
    for zi in range(n_z):
        d_z = demand[:, zi]
        features.append(float(np.mean(d_z)))       # 均值
        features.append(float(np.max(d_z)))        # 峰值
        features.append(float(np.std(d_z)))         # 标准差
        features.append(float(np.min(d_z)))        # 最小值

    # 逐区室外温度统计量
    for zi in range(n_z):
        # 温度是全局共享的 [T]，不区分 zone
        t_amb = model_input.T_ambient
        features.append(float(np.mean(t_amb)))      # 平均温度
        features.append(float(np.min(t_amb)))       # 最低温度

    # 全局交叉特征
    total_demand = demand.sum(axis=1)  # [T]
    features.append(float(np.max(total_demand)))    # 总峰值需求
    features.append(float(np.argmax(total_demand))) # 峰值时刻
    features.append(float(np.std(total_demand) / (np.mean(total_demand) + 1e-10)))  # 波动系数
    features.append(float(n_z))                     # zone 数量

    # Pad or truncate to n_features
    feat = np.array(features, dtype=np.float32)
    if len(feat) < n_features:
        feat = np.pad(feat, (0, n_features - len(feat)), mode="constant")
    else:
        feat = feat[:n_features]

    return feat


# ---------------------------------------------------------------------------
# Simple MLP (pure NumPy — no PyTorch dependency for inference)
# ---------------------------------------------------------------------------

@dataclass
class MLPWeights:
    """MLP 权重容器。

    Attributes
    ----------
    W1 : np.ndarray
        第一层权重 [hidden, input]。
    b1 : np.ndarray
        第一层偏置 [hidden]。
    W2 : np.ndarray
        第二层权重 [hidden, hidden]。
    b2 : np.ndarray
        第二层偏置 [hidden]。
    W3 : np.ndarray
        输出层权重 [output, hidden]。
    b3 : np.ndarray
        输出层偏置 [output]。
    """
    W1: np.ndarray
    b1: np.ndarray
    W2: np.ndarray
    b2: np.ndarray
    W3: np.ndarray
    b3: np.ndarray


class SimpleMLP:
    """三层 MLP 回归器——纯 NumPy 实现。

    用于从需求特征预测各层各 zone 的平均出力。
    无 PyTorch 依赖，推理轻量（<1ms）。

    Attributes
    ----------
    weights : MLPWeights | None
        MLP 权重。None 表示未训练。
    n_features : int
        输入特征维度。
    n_zones : int
        输出维度（zone 数量）。
    """

    def __init__(self, n_features: int = 12, n_zones: int = 4, hidden: int = 64) -> None:
        self.n_features = n_features
        self.n_zones = n_zones
        self.hidden = hidden
        self.weights: MLPWeights | None = None

    def _relu(self, x: np.ndarray) -> np.ndarray:
        return np.maximum(x, 0.0)

    def predict(self, features: np.ndarray) -> np.ndarray:
        """前向推理。

        Parameters
        ----------
        features : np.ndarray, shape [n_features]
            输入特征向量。

        Returns
        -------
        np.ndarray, shape [n_zones]
            各 zone 的预测平均出力 [MW]。
        """
        if self.weights is None:
            # 未训练——返回零预测（graceful degradation）
            return np.zeros(self.n_zones, dtype=np.float32)

        w = self.weights
        h1 = self._relu(features @ w.W1.T + w.b1)
        h2 = self._relu(h1 @ w.W2.T + w.b2)
        out = h2 @ w.W3.T + w.b3
        # ReLU 输出（出力非负）
        return np.maximum(out, 0.0).astype(np.float32)

    def fit(
        self,
        X: np.ndarray,
        Y: np.ndarray,
        epochs: int = 100,
        lr: float = 1e-3,
    ) -> None:
        """训练 MLP（简单 SGD）。

        Parameters
        ----------
        X : np.ndarray, shape [n_samples, n_features]
            训练特征。
        Y : np.ndarray, shape [n_samples, n_zones]
            训练目标（各 zone 平均出力）。
        epochs : int
            训练轮数。
        lr : float
            学习率。
        """
        n_samples, n_feat = X.shape
        n_out = Y.shape[1]
        h = self.hidden

        # Xavier 初始化
        rng = np.random.default_rng(42)
        w1 = rng.normal(0, np.sqrt(2.0 / n_feat), size=(h, n_feat)).astype(np.float32)
        b1 = np.zeros(h, dtype=np.float32)
        w2 = rng.normal(0, np.sqrt(2.0 / h), size=(h, h)).astype(np.float32)
        b2 = np.zeros(h, dtype=np.float32)
        w3 = rng.normal(0, np.sqrt(2.0 / h), size=(n_out, h)).astype(np.float32)
        b3 = np.zeros(n_out, dtype=np.float32)

        for epoch in range(epochs):
            # Forward
            z1 = X @ w1.T + b1  # [N, h]
            h1 = np.maximum(z1, 0.0)
            z2 = h1 @ w2.T + b2  # [N, h]
            h2 = np.maximum(z2, 0.0)
            pred = h2 @ w3.T + b3  # [N, n_out]
            pred = np.maximum(pred, 0.0)

            # Loss (MSE)
            diff = pred - Y
            loss = float(np.mean(diff ** 2))

            # Backward
            d_pred = 2.0 * diff / n_samples  # [N, n_out]
            d_pred = d_pred * (pred > 0).astype(np.float32)  # ReLU grad

            d_w3 = d_pred.T @ h2  # [n_out, h]
            d_b3 = d_pred.sum(axis=0)
            d_h2 = d_pred @ w3  # [N, h]

            d_h2 = d_h2 * (z2 > 0).astype(np.float32)
            d_w2 = d_h2.T @ h1
            d_b2 = d_h2.sum(axis=0)
            d_h1 = d_h2 @ w2

            d_h1 = d_h1 * (z1 > 0).astype(np.float32)
            d_w1 = d_h1.T @ X
            d_b1 = d_h1.sum(axis=0)

            # Update
            w1 -= lr * d_w1
            b1 -= lr * d_b1
            w2 -= lr * d_w2
            b2 -= lr * d_b2
            w3 -= lr * d_w3
            b3 -= lr * d_b3

            if epoch % 20 == 0:
                logger.debug("MLP training epoch %d: loss=%.4f", epoch, loss)

        self.weights = MLPWeights(W1=w1, b1=b1, W2=w2, b2=b2, W3=w3, b3=b3)
        logger.info("MLP trained: %d samples, %d features → %d zones", n_samples, n_feat, n_out)


# ---------------------------------------------------------------------------
# Warm-start predictor
# ---------------------------------------------------------------------------

@dataclass
class WarmStartPrediction:
    """热启动预测结果。

    Attributes
    ----------
    city_supply : dict[str, float]
        zone_id → 城市级平均出力 [MW]。
    zone_exchange : dict[str, float]
        zone_id → 区域级平均换热 [MW]。
    building_heat_pump : dict[str, float]
        zone_id → 用户级平均热泵出力 [MW]。
    """
    city_supply: dict[str, float]
    zone_exchange: dict[str, float]
    building_heat_pump: dict[str, float]


def predict_initial_solution(
    model_input: ModelInput,
    mlp: SimpleMLP | None = None,
) -> WarmStartPrediction | None:
    """预测 BCD 初始解。

    从需求特征预测各层各 zone 的平均出力，用于初始化
    coupling variable 的 target/actual 值。

    Parameters
    ----------
    model_input : ModelInput
        全系统数据注入。
    mlp : SimpleMLP or None
        预训练 MLP。None 时使用启发式初始化。

    Returns
    -------
    WarmStartPrediction or None
        预测结果。None 表示无法预测（graceful degradation）。
    """
    zone_ids = list(model_input.zone_ids)
    n_z = len(zone_ids)
    z_idx = {z: zi for zi, z in enumerate(model_input.zone_ids)}

    if mlp is not None and mlp.weights is not None:
        features = extract_demand_features(model_input, n_features=mlp.n_features)
        pred = mlp.predict(features)
        # 截断/填充到实际 zone 数
        if len(pred) < n_z:
            pred = np.pad(pred, (0, n_z - len(pred)), mode="edge")
        pred = pred[:n_z]
    else:
        # 启发式初始化：按需求比例分配
        pred = None

    city_supply: dict[str, float] = {}
    zone_exchange: dict[str, float] = {}
    building_heat_pump: dict[str, float] = {}

    for z in zone_ids:
        zi = z_idx[z]
        avg_demand = float(np.mean(model_input.demand[:, zi]))
        peak_demand = float(np.max(model_input.demand[:, zi]))

        if pred is not None:
            # 使用 MLP 预测值
            idx = zone_ids.index(z)
            city_supply[z] = float(pred[idx])
            zone_exchange[z] = float(pred[idx]) * 0.95  # 区域级略低（管网损失）
            building_heat_pump[z] = float(pred[idx]) * 0.90  # 用户级更低（需求响应）
        else:
            # 启发式：城市级 = 峰值 × 0.8（同时率），区域级 = 平均需求
            city_supply[z] = peak_demand * 0.8
            zone_exchange[z] = avg_demand * 1.03  # 含二次网损失
            building_heat_pump[z] = avg_demand

    return WarmStartPrediction(
        city_supply=city_supply,
        zone_exchange=zone_exchange,
        building_heat_pump=building_heat_pump,
    )


def apply_warmstart_to_hypergraph(
    hg: Any,
    prediction: WarmStartPrediction,
) -> None:
    """将热启动预测写入超图模型的 coupling variable。

    Parameters
    ----------
    hg : HypergraphModel
        超图模型（由 build_hypergraph_model 构建）。
    prediction : WarmStartPrediction
        热启动预测结果。
    """
    for cv in hg.city_to_zone:
        z = cv.zone_id
        if z in prediction.city_supply:
            cv.target_mw = prediction.city_supply[z]
            cv.actual_mw = prediction.city_supply[z]

    for cv in hg.zone_to_building:
        z = cv.zone_id
        if z in prediction.building_heat_pump:
            cv.target_mw = prediction.zone_exchange.get(z, cv.target_mw)
            cv.actual_mw = prediction.building_heat_pump[z]


# ---------------------------------------------------------------------------
# Training data generation
# ---------------------------------------------------------------------------

def generate_warmstart_training_data(
    model_input: ModelInput,
    n_samples: int = 50,
    noise_scale: float = 0.1,
) -> tuple[np.ndarray, np.ndarray]:
    """生成热启动 MLP 的训练数据。

    通过扰动需求向量生成多样本，每个样本的特征和目标
    （各 zone 平均出力）从 LP 最优解或启发式得到。

    Parameters
    ----------
    model_input : ModelInput
        基准数据注入。
    n_samples : int
        样本数量。
    noise_scale : float
        需求扰动幅度。

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        (X, Y) — 特征矩阵 [n_samples, n_features] 和目标矩阵 [n_samples, n_zones]。
    """
    rng = np.random.default_rng(123)
    zone_ids = list(model_input.zone_ids)
    n_z = len(zones := zone_ids)

    X_list: list[np.ndarray] = []
    Y_list: list[np.ndarray] = []

    for _ in range(n_samples):
        # 扰动需求
        noise = rng.uniform(1.0 - noise_scale, 1.0 + noise_scale, size=model_input.demand.shape)
        demand_perturbed = np.maximum(model_input.demand * noise, 0.0)

        # 创建扰动后的 ModelInput
        from dataclasses import replace
        mi_perturbed = replace(model_input, demand=demand_perturbed)

        # 提取特征
        features = extract_demand_features(mi_perturbed)

        # 目标：各 zone 平均需求（启发式——实际使用时可替换为 LP 最优解）
        targets = np.array([
            float(np.mean(demand_perturbed[:, zi]))
            for zi in range(n_z)
        ], dtype=np.float32)

        X_list.append(features)
        Y_list.append(targets)

    X = np.stack(X_list, axis=0)
    Y = np.stack(Y_list, axis=0)
    return X, Y


def train_warmstart_mlp(
    model_input: ModelInput,
    n_samples: int = 50,
    epochs: int = 100,
    hidden: int = 64,
) -> SimpleMLP:
    """训练热启动 MLP。

    Parameters
    ----------
    model_input : ModelInput
        基准数据注入。
    n_samples : int
        训练样本数。
    epochs : int
        训练轮数。
    hidden : int
        隐层维度。

    Returns
    -------
    SimpleMLP
        训练好的 MLP。
    """
    n_z = len(model_input.zone_ids)
    mlp = SimpleMLP(n_features=12, n_zones=n_z, hidden=hidden)

    X, Y = generate_warmstart_training_data(model_input, n_samples=n_samples)
    mlp.fit(X, Y, epochs=epochs)

    return mlp
