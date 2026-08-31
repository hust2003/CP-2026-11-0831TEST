"""MLP 代理模型——加速 NSGA-II 管网拓扑优化的 LP 评估。

NSGA-II 需要评估 ~5000 个个体，每个做一次完整 LP 需要 ~30s → 不可行。
代理模型将 LP 评估加速到 <1ms：通过拉丁超立方采样生成 DoE 训练集，
训练纯 NumPy MLP 回归器从 8 维拓扑特征预测 2 维目标（成本 + 排放）。

架构：

1. **特征提取**：从染色体（edge_select + 管径档）提取 8 维拓扑特征
   （总长度/平均管径/建筑数/最远距/冗余度/设计负荷/长度标准差/入口数）。
2. **DoE 采样**：拉丁超立方在 8 维特征空间均匀采样，映射到染色体空间。
3. **MLP 回归器**：纯 NumPy 实现，ReLU + Adam，z-score 标准化。
4. **在线校准**：每 10 代对 top-10 个体真 LP 校准，控制代理误差。

训练数据：DoE 采样 + 真 LP 评估（通过 ``solve_fn`` 注入）。
无 LP 时 gracefully degrade——抛 RuntimeError。

References
----------
algorithm/05 —— 最优基分段常数性质 + VC 维
algorithm/10 —— GIS 候选管段生成
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from thermanexus.forge.topology_secondary import SecondaryChromosome

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Feature extraction
# ---------------------------------------------------------------------------

# 8 维特征名（与 extract_features 返回顺序一致）
FEATURE_NAMES: list[str] = [
    "topology_total_length_m",
    "diameter_mean_mm",
    "n_buildings",
    "max_distance_m",
    "redundancy_ratio",
    "zone_design_load_mw",
    "pipe_length_std_m",
    "n_entry_nodes",
]


def extract_features(
    chromosome: SecondaryChromosome,
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
    zone_design_load_mw: float,
) -> np.ndarray:
    """从染色体提取 8 维拓扑特征向量。

    特征包括：
    - topology_total_length_m：选中管段总长度
    - diameter_mean_mm：选中管段平均管径
    - n_buildings：建筑数（固定值）
    - max_distance_m：最远建筑距最近入口的距离
    - redundancy_ratio：冗余度 = 选中边数 / MST 边数
    - zone_design_load_mw：设计热负荷
    - pipe_length_std_m：选中管段长度标准差
    - n_entry_nodes：入口节点数

    Parameters
    ----------
    chromosome : SecondaryChromosome
        NSGA-II 个体。
    candidate_edges : list[tuple[str, str, float]]
        候选管段 (from_node, to_node, length_m)。
    entry_nodes : list[str]
        入口节点 id 列表。
    building_nodes : list[str]
        建筑节点 id 列表。
    zone_design_load_mw : float
        设计热负荷 [MW]。

    Returns
    -------
    np.ndarray, shape [8]
        8 维特征向量。

    Raises
    ------
    ValueError
        染色体维度与候选边数不匹配。
    """
    from thermanexus.forge.topology_secondary import SECONDARY_DN_MM

    n_edges = len(candidate_edges)
    if len(chromosome.edge_select) != n_edges:
        raise ValueError(
            f"chromosome edge_select length ({len(chromosome.edge_select)}) "
            f"!= candidate_edges ({n_edges})"
        )
    if len(chromosome.diameter_idx) != n_edges:
        raise ValueError(
            f"chromosome diameter_idx length ({len(chromosome.diameter_idx)}) "
            f"!= candidate_edges ({n_edges})"
        )

    selected = chromosome.edge_select  # np.ndarray, bool
    n_selected = int(np.sum(selected))

    # 选中管段长度和管径
    selected_lengths = [
        length_m for i, (_, _, length_m) in enumerate(candidate_edges)
        if selected[i]
    ]
    selected_diameters = [
        SECONDARY_DN_MM[int(chromosome.diameter_idx[i])]
        for i in range(n_edges) if selected[i]
    ]

    # 1. topology_total_length_m
    topology_total_length_m = float(sum(selected_lengths)) if selected_lengths else 0.0

    # 2. diameter_mean_mm
    diameter_mean_mm = float(np.mean(selected_diameters)) if selected_diameters else 0.0

    # 3. n_buildings (固定值)
    n_buildings = float(len(building_nodes))

    # 4. max_distance_m：最远建筑距最近入口的距离
    #    简化：用候选边长度近似——建筑到入口的距离即连接它的管段长度
    #    取所有选中管段中最长者作为上界估计
    max_distance_m = float(max(selected_lengths)) if selected_lengths else 0.0

    # 5. redundancy_ratio：冗余度 = 选中边数 / MST 边数
    #    MST 边数 = n_nodes - 1（连接所有建筑 + 入口的最小边数）
    n_nodes = len(building_nodes) + len(entry_nodes)
    n_mst = max(n_nodes - 1, 1)
    redundancy_ratio = n_selected / n_mst if n_mst > 0 else 0.0

    # 6. zone_design_load_mw
    #    直接使用传入值

    # 7. pipe_length_std_m
    pipe_length_std_m = float(np.std(selected_lengths)) if len(selected_lengths) > 1 else 0.0

    # 8. n_entry_nodes
    n_entry_nodes = float(len(entry_nodes))

    features = np.array(
        [
            topology_total_length_m,
            diameter_mean_mm,
            n_buildings,
            max_distance_m,
            redundancy_ratio,
            zone_design_load_mw,
            pipe_length_std_m,
            n_entry_nodes,
        ],
        dtype=np.float64,
    )

    if np.any(np.isnan(features)):
        raise ValueError(
            f"Feature extraction produced NaN: "
            f"{dict(zip(FEATURE_NAMES, features, strict=False))}"
        )

    return features


# ---------------------------------------------------------------------------
# DoE sampling
# ---------------------------------------------------------------------------


def generate_doe_samples(
    n_samples: int,
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
    zone_design_load_mw: float,
    seed: int = 42,
) -> tuple[list[SecondaryChromosome], np.ndarray]:
    """拉丁超立方采样生成 DoE 训练样本。

    在特征空间均匀采样，映射到染色体空间：
    - edge_select 概率从 LHS 维 0 采样
    - 管径档从 LHS 维 1 映射到 SECONDARY_DN_MM 档

    Parameters
    ----------
    n_samples : int
        采样数量。
    candidate_edges : list[tuple[str, str, float]]
        候选管段 (from_node, to_node, length_m)。
    entry_nodes : list[str]
        入口节点 id 列表。
    building_nodes : list[str]
        建筑节点 id 列表。
    zone_design_load_mw : float
        设计热负荷 [MW]。
    seed : int
        随机种子（可复现性）。

    Returns
    -------
    tuple[list[SecondaryChromosome], np.ndarray]
        (chromosomes_list, features_array) — 染色体列表和特征矩阵
        [n_samples, 8]。
    """
    from thermanexus.forge.topology_secondary import SECONDARY_DN_MM

    n_edges = len(candidate_edges)
    rng = np.random.default_rng(seed)
    n_dn = len(SECONDARY_DN_MM)

    # 拉丁超立方采样——2 维用于染色体生成（edge_select + diameter）
    from scipy.stats.qmc import LatinHypercube

    lhs = LatinHypercube(d=2, seed=rng)
    samples = lhs.random(n=n_samples)  # [n_samples, 2] in [0, 1]

    chromosomes: list[SecondaryChromosome] = []
    features_list: list[np.ndarray] = []

    for i in range(n_samples):
        # edge_select: 维 0 → 选中概率，以 0.5 阈值决定选中
        edge_prob = samples[i, 0]
        edge_select = (rng.uniform(0.0, 1.0, size=n_edges) > (1.0 - edge_prob)).astype(bool)

        # 管径：维 1 → DN 档均匀采样，每个管段独立随机选档
        # 用 LHS 维 1 控制整体管径水平（偏置），rng 保持管段间多样性
        diam_bias = samples[i, 1]  # [0,1] 管径水平偏置
        diameter_idx = np.array([
            min(int((diam_bias + rng.random()) / 2 * n_dn), n_dn - 1)
            for _ in range(n_edges)
        ], dtype=int)

        chromo = SecondaryChromosome(
            edge_select=edge_select,
            diameter_idx=diameter_idx,
        )
        chromosomes.append(chromo)

        # 提取特征
        feat = extract_features(
            chromo, candidate_edges, entry_nodes, building_nodes,
            zone_design_load_mw,
        )
        features_list.append(feat)

    features_array = np.stack(features_list, axis=0)
    return chromosomes, features_array


# ---------------------------------------------------------------------------
# Surrogate MLP (pure NumPy — aligned with warmstart_mlp.py style)
# ---------------------------------------------------------------------------


@dataclass
class SurrogateMLP:
    """MLP 代理模型——纯 NumPy 实现。

    从 8 维拓扑特征预测 2 维目标（成本 + 排放）。
    无 PyTorch 依赖，推理轻量（<1ms）。

    Attributes
    ----------
    weights : list[np.ndarray]
        各层权重列表。
    biases : list[np.ndarray]
        各层偏置列表。
    feature_mean : np.ndarray
        特征均值 [8]（z-score 标准化用）。
    feature_std : np.ndarray
        特征标准差 [8]。
    target_mean : np.ndarray
        目标均值 [2]。
    target_std : np.ndarray
        目标标准差 [2]。
    is_trained : bool
        是否已训练。
    training_loss : list[float]
        训练损失历史。
    """

    weights: list[np.ndarray] = field(default_factory=list)
    biases: list[np.ndarray] = field(default_factory=list)
    feature_mean: np.ndarray = field(
        default_factory=lambda: np.zeros(8, dtype=np.float64)
    )
    feature_std: np.ndarray = field(
        default_factory=lambda: np.ones(8, dtype=np.float64)
    )
    target_mean: np.ndarray = field(
        default_factory=lambda: np.zeros(2, dtype=np.float64)
    )
    target_std: np.ndarray = field(
        default_factory=lambda: np.ones(2, dtype=np.float64)
    )
    is_trained: bool = False
    training_loss: list[float] = field(default_factory=list)


def _relu(x: np.ndarray) -> np.ndarray:
    """ReLU 激活函数。"""
    return np.maximum(x, 0.0)  # type: ignore[no-any-return]


def _initialize_weights(
    layers: list[int], rng: np.random.Generator,
) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """Xavier 初始化 MLP 权重。

    Parameters
    ----------
    layers : list[int]
        各层维度列表 [input, hidden1, hidden2, ..., output]。
    rng : np.random.Generator
        随机数生成器。

    Returns
    -------
    tuple[list[np.ndarray], list[np.ndarray]]
        (weights, biases) — 权重和偏置列表。
    """
    weights: list[np.ndarray] = []
    biases: list[np.ndarray] = []
    for i in range(len(layers) - 1):
        fan_in = layers[i]
        fan_out = layers[i + 1]
        w = rng.normal(
            0, np.sqrt(2.0 / fan_in), size=(fan_out, fan_in)
        ).astype(np.float64)
        b = np.zeros(fan_out, dtype=np.float64)
        weights.append(w)
        biases.append(b)
    return weights, biases


def train_surrogate(
    surrogate: SurrogateMLP,
    X: np.ndarray,
    Y: np.ndarray,
    hidden_layers: tuple[int, ...] = (64, 32),
    learning_rate: float = 1e-3,
    n_epochs: int = 500,
    batch_size: int = 32,
    validation_split: float = 0.2,
    seed: int = 42,
) -> SurrogateMLP:
    """训练 MLP 代理模型（Adam 优化器 + 纯 NumPy）。

    使用 ReLU 激活、z-score 标准化、Adam 优化。
    训练损失记录在 ``surrogate.training_loss``。

    Parameters
    ----------
    surrogate : SurrogateMLP
        代理模型实例（就地更新）。
    X : np.ndarray, shape [n_samples, 8]
        训练特征矩阵。
    Y : np.ndarray, shape [n_samples, 2]
        训练目标矩阵 [cost, emission]。
    hidden_layers : tuple of int
        隐层维度。默认 (64, 32)。
    learning_rate : float
        Adam 学习率。默认 1e-3。
    n_epochs : int
        训练轮数。默认 500。
    batch_size : int
        Mini-batch 大小。默认 32。
    validation_split : float
        验证集比例。默认 0.2。
    seed : int
        随机种子（可复现性）。

    Returns
    -------
    SurrogateMLP
        训练后的代理模型（与输入同一实例）。

    Raises
    ------
    ValueError
        输入维度不匹配或含 NaN。
    """
    # 输入验证
    if X.shape[0] != Y.shape[0]:
        raise ValueError(
            f"X rows ({X.shape[0]}) != Y rows ({Y.shape[0]})"
        )
    if X.shape[1] != 8:
        raise ValueError(f"X must have 8 features, got {X.shape[1]}")
    if Y.shape[1] != 2:
        raise ValueError(f"Y must have 2 targets, got {Y.shape[1]}")
    if np.any(np.isnan(X)) or np.any(np.isnan(Y)):
        raise ValueError("X or Y contains NaN")
    if n_epochs < 1:
        raise ValueError(f"n_epochs must be >= 1, got {n_epochs}")

    n_samples = X.shape[0]
    if n_samples < 2:
        raise ValueError(f"Need >= 2 samples to train, got {n_samples}")

    # z-score 标准化
    surrogate.feature_mean = X.mean(axis=0)
    surrogate.feature_std = X.std(axis=0) + 1e-10
    surrogate.target_mean = Y.mean(axis=0)
    surrogate.target_std = Y.std(axis=0) + 1e-10

    X_norm = (X - surrogate.feature_mean) / surrogate.feature_std
    Y_norm = (Y - surrogate.target_mean) / surrogate.target_std

    # 训练/验证分割
    n_val = max(1, int(n_samples * validation_split))
    n_train = n_samples - n_val
    # 随机打乱
    rng = np.random.default_rng(seed)
    perm = rng.permutation(n_samples)
    train_idx = perm[:n_train]
    val_idx = perm[n_train:]

    X_train, Y_train = X_norm[train_idx], Y_norm[train_idx]
    X_val, Y_val = X_norm[val_idx], Y_norm[val_idx]

    # 初始化权重
    layers = [8] + list(hidden_layers) + [2]
    weights, biases = _initialize_weights(layers, rng)

    # Adam 状态
    m_w = [np.zeros_like(w) for w in weights]
    v_w = [np.zeros_like(w) for w in weights]
    m_b = [np.zeros_like(b) for b in biases]
    v_b = [np.zeros_like(b) for b in biases]
    beta1, beta2, eps = 0.9, 0.999, 1e-8

    surrogate.training_loss = []
    best_val_loss = float("inf")
    patience_counter = 0
    patience = max(50, n_epochs // 5)

    for epoch in range(1, n_epochs + 1):
        # Mini-batch 训练
        batch_perm = rng.permutation(n_train)
        epoch_loss = 0.0
        n_batches = 0

        for start in range(0, n_train, batch_size):
            end = min(start + batch_size, n_train)
            batch_idx = batch_perm[start:end]
            Xb = X_train[batch_idx]
            Yb = Y_train[batch_idx]
            bs = Xb.shape[0]

            # Forward
            activations = [Xb]
            pre_activations = []
            h = Xb
            for w, b in zip(weights, biases, strict=False):
                z = h @ w.T + b  # [bs, out]
                pre_activations.append(z)
                h = _relu(z)
                activations.append(h)
            pred = h  # 输出层也用 ReLU（成本/排放非负）
            pred = np.maximum(pred, 0.0)

            # Loss (MSE)
            diff = pred - Yb
            loss = float(np.mean(diff ** 2))
            epoch_loss += loss * bs
            n_batches += 1

            # Backward
            d_pred = 2.0 * diff / bs  # [bs, out]
            d_pred = d_pred * (pred > 0).astype(np.float64)  # ReLU grad

            # 从输出层反向传播
            grads_w: list[np.ndarray] = []
            grads_b: list[np.ndarray] = []
            delta = d_pred  # [bs, out]
            for i in range(len(weights) - 1, -1, -1):
                # 梯度
                grad_w = delta.T @ activations[i]  # [out, in]
                grad_b = delta.sum(axis=0)  # [out]
                grads_w.insert(0, grad_w)
                grads_b.insert(0, grad_b)

                if i > 0:
                    delta = delta @ weights[i]  # [bs, in]
                    # ReLU 梯度
                    delta = delta * (pre_activations[i - 1] > 0).astype(np.float64)

            # Adam 更新
            for i in range(len(weights)):
                # 权重
                m_w[i] = beta1 * m_w[i] + (1 - beta1) * grads_w[i]
                v_w[i] = beta2 * v_w[i] + (1 - beta2) * grads_w[i] ** 2
                m_hat_w = m_w[i] / (1 - beta1 ** epoch)
                v_hat_w = v_w[i] / (1 - beta2 ** epoch)
                weights[i] -= learning_rate * m_hat_w / (np.sqrt(v_hat_w) + eps)

                # 偏置
                m_b[i] = beta1 * m_b[i] + (1 - beta1) * grads_b[i]
                v_b[i] = beta2 * v_b[i] + (1 - beta2) * grads_b[i] ** 2
                m_hat_b = m_b[i] / (1 - beta1 ** epoch)
                v_hat_b = v_b[i] / (1 - beta2 ** epoch)
                biases[i] -= learning_rate * m_hat_b / (np.sqrt(v_hat_b) + eps)

        # 训练损失
        avg_train_loss = epoch_loss / max(n_batches, 1)
        surrogate.training_loss.append(avg_train_loss)

        # 验证损失
        h_val = X_val
        for w, b in zip(weights, biases, strict=False):
            h_val = _relu(h_val @ w.T + b)
        pred_val = np.maximum(h_val, 0.0)
        val_loss = float(np.mean((pred_val - Y_val) ** 2))

        # Early stopping
        if val_loss < best_val_loss:
            best_val_loss = val_loss
            patience_counter = 0
        else:
            patience_counter += 1

        if epoch % 100 == 0 or epoch == 1:
            logger.debug(
                "Surrogate epoch %d: train_loss=%.6f, val_loss=%.6f",
                epoch, avg_train_loss, val_loss,
            )

        if patience_counter >= patience:
            logger.info(
                "Surrogate early stopping at epoch %d (val_loss=%.6f)",
                epoch, best_val_loss,
            )
            break

    # 保存训练后的权重
    surrogate.weights = [w.copy() for w in weights]
    surrogate.biases = [b.copy() for b in biases]
    surrogate.is_trained = True

    logger.info(
        "Surrogate trained: %d samples, %d features → %d targets, "
        "epochs=%d, final_loss=%.6f",
        n_samples, 8, 2, len(surrogate.training_loss),
        surrogate.training_loss[-1] if surrogate.training_loss else float("nan"),
    )
    return surrogate


def predict(surrogate: SurrogateMLP, features: np.ndarray) -> np.ndarray:  # noqa: A001
    """代理模型推理（支持单样本和批量）。

    Parameters
    ----------
    surrogate : SurrogateMLP
        训练后的代理模型。
    features : np.ndarray, shape [8] or [n_samples, 8]
        输入特征向量。

    Returns
    -------
    np.ndarray, shape [2] or [n_samples, 2]
        预测目标 [cost, emission]。

    Raises
    ------
    RuntimeError
        代理模型未训练。
    ValueError
        特征维度不匹配。
    """
    if not surrogate.is_trained:
        raise RuntimeError("SurrogateMLP is not trained — call train_surrogate first")
    if len(surrogate.weights) == 0:
        raise RuntimeError("SurrogateMLP has no weights")

    single_sample = features.ndim == 1
    if single_sample:
        features = features[np.newaxis, :]  # [1, 8]

    if features.shape[1] != 8:
        raise ValueError(f"Expected 8 features, got {features.shape[1]}")
    if np.any(np.isnan(features)):
        raise ValueError("Input features contain NaN")

    # 标准化
    X_norm = (features - surrogate.feature_mean) / surrogate.feature_std

    # Forward
    h = X_norm
    for w, b in zip(surrogate.weights, surrogate.biases, strict=False):
        h = _relu(h @ w.T + b)
    pred = np.maximum(h, 0.0)  # ReLU 输出（非负）

    # 反标准化
    pred = pred * surrogate.target_std + surrogate.target_mean

    if single_sample:
        return pred[0]  # type: ignore[no-any-return]
    return pred  # type: ignore[no-any-return]


# ---------------------------------------------------------------------------
# End-to-end training pipeline
# ---------------------------------------------------------------------------


def build_and_train_surrogate(
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
    zone_design_load_mw: float,
    supply_temp_C: float,
    return_temp_C: float,
    solve_fn: Callable[[SecondaryChromosome, float, float], tuple[float, float]],
    n_doe_samples: int = 300,
    seed: int = 42,
) -> SurrogateMLP:
    """端到端训练代理模型——DoE 采样 → 真 LP 评估 → MLP 训练。

    编排层调用入口。生成 DoE 样本后通过 ``solve_fn`` 做真 LP 评估，
    收集 (features, targets) 训练 MLP。

    Parameters
    ----------
    candidate_edges : list[tuple[str, str, float]]
        候选管段 (from_node, to_node, length_m)。
    entry_nodes : list[str]
        入口节点 id 列表。
    building_nodes : list[str]
        建筑节点 id 列表。
    zone_design_load_mw : float
        设计热负荷 [MW]。
    supply_temp_C : float
        供水温度 [°C]。
    return_temp_C : float
        回水温度 [°C]。
    solve_fn : Callable
        真 LP 评估函数 ``(chromosome, supply_temp_C, return_temp_C) ->
        (cost, emission)``。由编排层注入。
    n_doe_samples : int
        DoE 采样数。默认 300。
    seed : int
        随机种子。

    Returns
    -------
    SurrogateMLP
        训练好的代理模型。
    """
    logger.info(
        "Building surrogate: n_doe_samples=%d, n_edges=%d, n_buildings=%d",
        n_doe_samples, len(candidate_edges), len(building_nodes),
    )

    # 1. DoE 采样
    chromosomes, X = generate_doe_samples(
        n_samples=n_doe_samples,
        candidate_edges=candidate_edges,
        entry_nodes=entry_nodes,
        building_nodes=building_nodes,
        zone_design_load_mw=zone_design_load_mw,
        seed=seed,
    )

    # 2. 真 LP 评估
    valid_features: list[np.ndarray] = []
    Y_list: list[np.ndarray] = []
    for i, chromo in enumerate(chromosomes):
        try:
            cost, emission = solve_fn(chromo, supply_temp_C, return_temp_C)
            if np.isnan(cost) or np.isnan(emission):
                logger.warning("DoE sample %d: NaN result, skipping", i)
                continue
            valid_features.append(X[i])
            Y_list.append(np.array([cost, emission], dtype=np.float64))
        except Exception as e:
            logger.warning("DoE sample %d: solve_fn failed: %s", i, e)
            continue

    n_valid = len(Y_list)
    if n_valid < 10:
        raise RuntimeError(
            f"Too few valid DoE evaluations ({n_valid}) — cannot train surrogate"
        )

    Y = np.stack(Y_list, axis=0)
    X_valid = np.stack(valid_features, axis=0)

    logger.info("DoE evaluation: %d/%d valid samples", n_valid, n_doe_samples)

    # 3. 训练 MLP
    surrogate = SurrogateMLP()
    train_surrogate(surrogate, X_valid, Y, seed=seed)

    return surrogate


# ---------------------------------------------------------------------------
# Online calibration for NSGA-II
# ---------------------------------------------------------------------------


def evaluate_with_calibration(
    surrogate: SurrogateMLP,
    population: list[SecondaryChromosome],
    generation: int,
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
    zone_design_load_mw: float,
    supply_temp_C: float,
    return_temp_C: float,
    solve_fn: Callable[[SecondaryChromosome, float, float], tuple[float, float]],
    top_k: int = 10,
    calibration_period: int = 10,
) -> None:
    """NSGA-II 每代评估（含周期性真 LP 校准）。

    每 ``calibration_period`` 代对 ``top_k`` 个最优个体做真 LP 评估，
    就地更新 population 的 fitness，控制代理误差累积。

    Parameters
    ----------
    surrogate : SurrogateMLP
        代理模型。
    population : list[SecondaryChromosome]
        NSGA-II 种群（就地更新 fitness）。
    generation : int
        当前代数（从 0 计数）。
    candidate_edges : list[tuple[str, str, float]]
        候选管段 (from_node, to_node, length_m)。
    entry_nodes : list[str]
        入口节点 id 列表。
    building_nodes : list[str]
        建筑节点 id 列表。
    zone_design_load_mw : float
        设计热负荷 [MW]。
    supply_temp_C : float
        供水温度 [°C]。
    return_temp_C : float
        回水温度 [°C]。
    solve_fn : Callable
        真 LP 评估函数。
    top_k : int
        每代真 LP 评估的个体数。默认 10。
    calibration_period : int
        校准周期（代）。默认 10。
    """
    if not population:
        return

    # 代理模型评估全部个体
    features_list: list[np.ndarray] = []
    for chromo in population:
        feat = extract_features(
            chromo, candidate_edges, entry_nodes, building_nodes,
            zone_design_load_mw,
        )
        features_list.append(feat)

    X_all = np.stack(features_list, axis=0)
    predictions = predict(surrogate, X_all)

    # 填充 fitness（注意：SecondaryChromosome.fitness 是 3D tuple，
    # 代理预测 2D [cost, emission] 作为前两个分量，第三分量 0.0）
    for i, chromo in enumerate(population):
        pred_i = predictions[i]
        chromo.fitness = (float(pred_i[0]), float(pred_i[1]), 0.0)

    # 周期性真 LP 校准
    if generation % calibration_period == 0:
        logger.info(
            "Generation %d: calibrating top-%d with true LP",
            generation, top_k,
        )
        # 按成本排序取 top_k（成本越低越好）
        sorted_indices = sorted(
            range(len(population)),
            key=lambda i: float(predictions[i][0]),
        )[:top_k]

        for idx in sorted_indices:
            chromo = population[idx]
            try:
                cost, emission = solve_fn(chromo, supply_temp_C, return_temp_C)
                if not (np.isnan(cost) or np.isnan(emission)):
                    chromo.fitness = (cost, emission, 0.0)
                    logger.debug(
                        "Calibration individual %d: cost=%.2f, emission=%.2f",
                        idx, cost, emission,
                    )
            except Exception as e:
                logger.warning(
                    "Calibration individual %d: solve_fn failed: %s",
                    idx, e,
                )
