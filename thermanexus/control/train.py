"""ResMLP MPC 策略网络 — 状态 → 调度，通过 ONNX 推理。

架构：5 个残差块，hidden_dim=512，LayerNorm，GELU（约 1.3M 参数）。
输入：48h 负荷预测 + 当前 SOC + T_in + 时间特征（状态维度约 80）
输出：8 热源 × Z 分区调度 + 储热充放（动作维度约 30）

引用：algorithm/26 — ResMLP 策略网络设计。
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

import numpy as np
import torch

if TYPE_CHECKING:
    from collections.abc import Callable

    from torch.utils.data import DataLoader, TensorDataset

    from contracts import Config


class _ResMLPBlock(torch.nn.Module):
    """单个残差块：LayerNorm → Linear → GELU → Dropout → 残差。"""

    def __init__(self, dim: int, dropout: float) -> None:
        super().__init__()
        self.norm = torch.nn.LayerNorm(dim)
        self.fc1 = torch.nn.Linear(dim, dim * 4)
        self.act = torch.nn.GELU()
        self.drop = torch.nn.Dropout(dropout)
        self.fc2 = torch.nn.Linear(dim * 4, dim)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.norm(x)
        h = self.fc1(h)
        h = self.act(h)
        h = self.drop(h)
        h = self.fc2(h)
        return x + h  # type: ignore[no-any-return]


class _ResMLPModel(torch.nn.Module):
    """ResMLP 策略网络 — 状态 → 调度。

    5 个残差块，hidden_dim=512，LayerNorm，GELU（约 10.6M 参数）。
    """

    def __init__(
        self,
        state_dim: int,
        action_dim: int,
        hidden_dim: int = 512,
        n_blocks: int = 5,
        dropout: float = 0.1,
    ) -> None:
        super().__init__()
        self.input_proj = torch.nn.Linear(state_dim, hidden_dim)
        self.blocks = torch.nn.Sequential(
            *[_ResMLPBlock(hidden_dim, dropout) for _ in range(n_blocks)]
        )
        self.output_proj = torch.nn.Linear(hidden_dim, action_dim)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.input_proj(x)
        h = self.blocks(h)
        return self.output_proj(h)  # type: ignore[no-any-return]


def _resmlp_loss(
    pred: torch.Tensor,
    target: torch.Tensor,
    lambda_bal: float = 1.0,
) -> torch.Tensor:
    """MSE + 非负约束违反惩罚。

    与推导 26 §3.6 对齐：
    - λ_bal=1.0: 供需平衡约束（简化为非负惩罚）
    """
    mse = torch.nn.functional.mse_loss(pred, target)
    neg_violation = torch.relu(-pred).pow(2).mean()
    return mse + lambda_bal * neg_violation


def _synthetic_mpc_data(
    n_samples: int,
    state_dim: int,
    action_dim: int,
    seed: int = 42,
) -> TensorDataset:
    """合成 (state, action) 对。

    阶段 1 用随机数据验证训练链路；
    阶段 2 替换为 MPC LP rollout 生成的真实 (state, optimal_action)。
    """
    from torch.utils.data import TensorDataset

    rng = np.random.default_rng(seed)
    states = rng.standard_normal((n_samples, state_dim)).astype(np.float32)
    actions = rng.uniform(0, 50, (n_samples, action_dim)).astype(np.float32)
    return TensorDataset(torch.from_numpy(states), torch.from_numpy(actions))


class _TrainingLoop:
    """通用生产级训练循环。

    功能：
    - Early Stopping (patience, monitor val_loss)
    - CosineAnnealingLR scheduler
    - Gradient Clipping (clip_grad_norm_)
    - Checkpoint Manager (save best model state_dict)
    - Epoch logging (train/val loss + lr)
    """

    def __init__(
        self,
        model: torch.nn.Module,
        optimizer: torch.optim.Optimizer,
        loss_fn: Callable[[torch.Tensor, torch.Tensor], torch.Tensor],
        device: str = "cpu",
    ) -> None:
        self.model = model
        self.optimizer = optimizer
        self.loss_fn = loss_fn
        self.device = device
        self.model.to(device)

    def fit(
        self,
        train_loader: DataLoader[Any],
        val_loader: DataLoader[Any],
        epochs: int,
        patience: int = 20,
        gradient_clip: float = 1.0,
        output_path: str = "models/best_model.pt",
    ) -> dict[str, list[float]]:
        """训练 + 验证 + checkpoint + early stopping。

        Returns
        -------
        history : dict
            {"train_loss": [...], "val_loss": [...], "lr": [...]}
        """
        from torch.optim.lr_scheduler import CosineAnnealingLR

        scheduler = CosineAnnealingLR(self.optimizer, T_max=epochs, eta_min=1e-5)
        best_val_loss = float("inf")
        patience_counter = 0
        history: dict[str, list[float]] = {"train_loss": [], "val_loss": [], "lr": []}

        for epoch in range(epochs):
            # ── Train ──
            self.model.train()
            train_loss = 0.0
            n_batches = 0
            for x, y in train_loader:
                x, y = x.to(self.device), y.to(self.device)
                self.optimizer.zero_grad()
                pred = self.model(x)
                loss = self.loss_fn(pred, y)
                loss.backward()  # type: ignore[no-untyped-call]
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), gradient_clip)
                self.optimizer.step()
                train_loss += float(loss.item())
                n_batches += 1
            train_loss /= n_batches

            # ── Validate ──
            self.model.eval()
            val_loss = 0.0
            n_val = 0
            with torch.no_grad():
                for x, y in val_loader:
                    x, y = x.to(self.device), y.to(self.device)
                    pred = self.model(x)
                    loss = self.loss_fn(pred, y)
                    val_loss += float(loss.item())
                    n_val += 1
            val_loss /= n_val

            scheduler.step()
            current_lr = float(scheduler.get_last_lr()[0])

            history["train_loss"].append(train_loss)
            history["val_loss"].append(val_loss)
            history["lr"].append(current_lr)

            print(
                f"Epoch {epoch + 1}/{epochs} | train={train_loss:.4f} "
                f"| val={val_loss:.4f} | lr={current_lr:.2e}"
            )

            # ── Checkpoint + Early Stopping ──
            if val_loss < best_val_loss:
                best_val_loss = val_loss
                patience_counter = 0
                torch.save(self.model.state_dict(), output_path)
            else:
                patience_counter += 1
                if patience_counter >= patience:
                    print(f"Early stopping at epoch {epoch + 1}")
                    break

        # Restore best
        self.model.load_state_dict(torch.load(output_path, weights_only=True))
        return history


def _export_resmlp_onnx(
    model: torch.nn.Module,
    state_dim: int,
    output_path: str,
    source_ids: list[str] | None = None,
    zone_ids: list[str] | None = None,
) -> None:
    """导出 ResMLP 为 ONNX fp16。

    Parameters
    ----------
    model : nn.Module
        训练好的 ResMLP 模型。
    state_dim : int
        状态维度。
    output_path : str
        ONNX 输出路径。
    source_ids : list[str] or None
        热源 ID 列表，写入 ONNX metadata。
    zone_ids : list[str] or None
        分区 ID 列表，写入 ONNX metadata。
    """
    import onnx

    # ONNX 导出前把模型移回 CPU（避免 device mismatch：训练在 GPU 上，
    # 但 dummy 输入在 CPU → torch.export 报 FakeTensorDeviceMismatchError）。
    model_cpu = model.to("cpu")
    model_cpu.eval()
    dummy = torch.randn(1, state_dim)

    onnx_path_tmp = output_path.replace(".onnx", "_fp32.onnx")
    torch.onnx.export(
        model_cpu,
        (dummy,),
        onnx_path_tmp,
        input_names=["input"],
        output_names=["output"],
        dynamic_axes={"input": {0: "batch"}, "output": {0: "batch"}},
        opset_version=18,
    )

    # fp16 量化
    from onnxconverter_common.float16 import convert_float_to_float16

    model_fp32 = onnx.load(onnx_path_tmp)
    model_fp16 = convert_float_to_float16(model_fp32)

    # 写入 metadata
    output_proj = model.output_proj if isinstance(model.output_proj, torch.nn.Linear) else None
    action_dim_actual = output_proj.out_features if output_proj is not None else state_dim
    metadata: dict[str, str] = {
        "state_dim": str(state_dim),
        "action_dim": str(action_dim_actual),
    }
    if source_ids:
        metadata["source_ids"] = ",".join(source_ids)
    if zone_ids:
        metadata["zone_ids"] = ",".join(zone_ids)
    for key, value in metadata.items():
        entry = model_fp16.metadata_props.add()
        entry.key = key
        entry.value = value

    onnx.save(model_fp16, output_path)
    os.remove(onnx_path_tmp)


class MPCPolicy:
    """ResMLP MPC policy network for NN-mode control.

    Loads a pre-trained ONNX model and maps (state, forecast) pairs
    to first-hour dispatch actions. The raw output is then projected
    to feasibility by ``project_to_feasible()`` in the MPC inference chain.

    Parameters
    ----------
    onnx_path : str
        Path to ``mpc_policy.onnx`` (fp16, ~2.6 MB).
    session : onnxruntime.InferenceSession or None
        Pre-built ONNX session to reuse.  When provided, the session is reused
        instead of constructing a new one from ``onnx_path`` (avoids the
        5–50 ms cold-start cost per control step).  Metadata (input/output
        names, ``state_dim``, ``source_ids``/``zone_ids``) is still read from
        the given session.  ``onnx_path`` is still required because it is used
        for the file-existence check when ``session`` is ``None``.
    """

    def __init__(self, onnx_path: str, session: Any = None) -> None:
        if session is not None:
            self._session = session
        else:
            if not os.path.exists(onnx_path):
                raise FileNotFoundError(
                    f"ONNX model not found: {onnx_path}. "
                    f"Run train_mpc_policy() to generate the model first."
                )

            import onnxruntime as ort

            self._session = ort.InferenceSession(onnx_path)
        self._input_name = self._session.get_inputs()[0].name
        self._output_name = self._session.get_outputs()[0].name

        # Store expected input dimension
        input_shape = self._session.get_inputs()[0].shape
        self._state_dim = input_shape[1] if len(input_shape) > 1 else 80

        # Detect if model expects fp16 input
        self._fp16_input = False
        input_type = self._session.get_inputs()[0].type
        if "float16" in str(input_type):
            self._fp16_input = True

        # Read source/zone IDs from ONNX metadata
        self.source_ids: list[str] = []
        self.zone_ids: list[str] = []
        meta = self._session.get_modelmeta()
        if meta.custom_metadata_map:
            src_str = meta.custom_metadata_map.get("source_ids", "")
            zone_str = meta.custom_metadata_map.get("zone_ids", "")
            if src_str:
                self.source_ids = src_str.split(",")
            if zone_str:
                self.zone_ids = zone_str.split(",")

        # Fallback for models without metadata
        if not self.source_ids:
            self.source_ids = [f"src_{i}" for i in range(8)]
        if not self.zone_ids:
            self.zone_ids = [f"zone_{i}" for i in range(4)]

    def predict(self, state: dict[str, Any]) -> dict[str, dict[str, float]]:
        """Map current state to dispatch action.

        Parameters
        ----------
        state : dict
            MPC state with keys:
            - ``T_indoor`` (list[float]): indoor temperature per zone
            - ``soc`` (list[float]): storage SOC per unit
            - ``T_out_recent`` (list[float]): past 72h outdoor temp

        Returns
        -------
        dict[str, dict[str, float]]
            Dispatch: {source_id: {zone_id: MW}}.
        """
        t_indoor = np.array(state["T_indoor"], dtype=np.float32)
        soc = np.array(state["soc"], dtype=np.float32)
        t_out_recent = np.array(state["T_out_recent"], dtype=np.float32)

        # Concatenate: [t_indoor (Z), soc (S), t_out_recent (72)]
        input_vec = np.concatenate([t_indoor, soc, t_out_recent])

        # Pad or truncate to match model's expected state dimension
        if len(input_vec) < self._state_dim:
            input_vec = np.pad(input_vec, (0, self._state_dim - len(input_vec)))
        elif len(input_vec) > self._state_dim:
            input_vec = input_vec[: self._state_dim]

        input_tensor = np.expand_dims(input_vec, axis=0)

        # Convert to fp16 if model expects it
        if self._fp16_input:
            input_tensor = input_tensor.astype(np.float16)

        input_tensor = input_tensor.astype(np.float16 if self._fp16_input else np.float32)

        outputs = self._session.run([self._output_name], {self._input_name: input_tensor})
        action = outputs[0][0]  # shape: [action_dim]

        # Convert output to float32 if needed
        action = action.astype(np.float32)

        # Unpack action vector into dispatch dict
        dispatch: dict[str, dict[str, float]] = {}

        idx = 0
        for src_id in self.source_ids:
            dispatch[src_id] = {}
            for zone_id in self.zone_ids:
                if idx < len(action):
                    dispatch[src_id][zone_id] = float(max(action[idx], 0.0))
                else:
                    dispatch[src_id][zone_id] = 0.0
                idx += 1

        return dispatch


def _make_dummy_policy_onnx(output_path: str, state_dim: int = 80, action_dim: int = 32) -> None:
    """Generate a synthetic ResMLP ONNX model for inference-path testing.

    Creates a minimal ONNX graph that:
    - Takes state input [1, state_dim]
    - Outputs dispatch [1, action_dim] with uniform values (10 MW per source-zone pair)
    """
    import onnx
    from onnx import TensorProto, helper

    input_tensor = helper.make_tensor_value_info("input", TensorProto.FLOAT, [1, state_dim])
    output_tensor = helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, action_dim])

    # Constant output: uniform dispatch of 10 MW
    const_output = helper.make_tensor(
        name="const_out",
        data_type=TensorProto.FLOAT,
        dims=[1, action_dim],
        vals=[10.0] * action_dim,
    )

    const_node = helper.make_node(
        "Constant",
        inputs=[],
        outputs=["output"],
        value=const_output,
    )

    graph = helper.make_graph(
        nodes=[const_node],
        name="synthetic_policy",
        inputs=[input_tensor],
        outputs=[output_tensor],
        initializer=[],
    )

    opset_id = helper.make_opsetid("", 21)
    model = helper.make_model(
        graph, producer_name="thermanexus-synthetic", opset_imports=[opset_id]
    )
    onnx.save(model, output_path)


def _resolve_mpc_defaults(
    n_samples: int | None, epochs: int | None, resmlp_cfg: dict[str, Any]
) -> tuple[int, int]:
    """合成样本数/训练轮数：显式参数优先，否则取 ``training.yaml`` 的 resmlp 值。"""
    ns = (
        n_samples
        if n_samples is not None
        else int(resmlp_cfg["synthetic"]["n_samples"])
    )
    ep = epochs if epochs is not None else int(resmlp_cfg["max_epochs"])
    return ns, ep


def train_mpc_policy(
    config: Config,
    n_samples: int | None = None,
    output_path: str = "models/mpc_policy.onnx",
    epochs: int | None = None,
    states: np.ndarray | None = None,
    actions: np.ndarray | None = None,
) -> dict[str, list[float]]:
    """Offline training of the ResMLP MPC policy network.

    Training pipeline:

    1. Load YAML config.
    2. Generate synthetic (state, action) data；或 ``states``/``actions``
       给定域内 BC 数据（阶段 2：LP 闭环 rollout 收集，``scripts/
       retrain_mpc_domain.py`` 调用）。
    3. Train ResMLP: MSE loss + constraint violation penalty.
    4. Export ONNX fp16 → ``output_path``.

    Parameters
    ----------
    config : Config
        Top-level configuration（推断 source/zone IDs 写入 ONNX metadata）。
    n_samples : int or None
        Number of synthetic samples. ``None`` 时取 ``training.yaml``
        的 ``resmlp.synthetic.n_samples``。
    output_path : str
        Path for the exported ONNX model.
    epochs : int or None
        Number of training epochs. ``None`` 时取 ``training.yaml``
        的 ``resmlp.max_epochs``。
    states : np.ndarray or None
        域内 BC 状态矩阵 [N, state_dim]（已按 ``MPCPolicy.predict`` 口径
        拼装并 pad 到 state_dim；state_dim 由 YAML 决定，推理侧按 80 pad）。
        ``None`` = 阶段 1 合成数据（现状行为）。
    actions : np.ndarray or None
        域内 BC 动作矩阵 [N, action_dim]（LP 首小时 dispatch，按
        ``config`` 的 source_ids × zone_ids 顺序展平）。``None`` = 合成。

    Returns
    -------
    dict[str, list[float]]
        训练历史 ``{"train_loss": [...], "val_loss": [...], "lr": [...]}``
        （每 epoch 记录，供收敛趋势分析）。
    """
    import logging
    import os

    from torch.utils.data import DataLoader, TensorDataset, random_split

    from thermanexus.control.forecast import _load_training_cfg

    logger = logging.getLogger(__name__)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    # ── 1. Load config ──
    cfg = _load_training_cfg()
    resmlp_cfg = cfg["resmlp"]
    seed = cfg.get("seed", 42)
    torch.manual_seed(seed)
    n_samples, epochs = _resolve_mpc_defaults(n_samples, epochs, resmlp_cfg)

    # ── 2. Infer dimensions from Config ──
    n_sources = 0
    n_zones = 0
    source_ids = None
    zone_ids = None
    if config is not None:
        tech = getattr(config, "technologies", None)
        if tech:
            sources = getattr(tech, "sources", {})
            n_sources = len(sources)
            source_ids = list(sources.keys()) if n_sources > 0 else None
        spatial = getattr(config, "spatial", None)
        if spatial:
            zones = getattr(spatial, "zones", [])
            n_zones = len(zones)
            zone_ids = [z.id for z in zones] if n_zones > 0 else None

    state_dim = resmlp_cfg["state_dim"]
    action_dim = n_sources * n_zones if n_sources > 0 and n_zones > 0 else resmlp_cfg["action_dim"]

    # ── 3. Generate training data ──
    if states is not None or actions is not None:
        # 域内 BC 数据（阶段 2）：必须成对提供；维度与 config 推断结果
        # 一致性校验（显式失败，不静默截断——与 MPCPolicy.predict 的
        # pad/截断语义不同，那是推理侧兼容旧模型，训练侧不允许丢信息）。
        if states is None or actions is None:
            raise ValueError(
                "states and actions must be provided together for domain BC training"
            )
        if states.shape[0] != actions.shape[0]:
            raise ValueError(
                f"states/actions n_samples 不一致：{states.shape[0]} vs "
                f"{actions.shape[0]}"
            )
        if action_dim != actions.shape[1]:
            raise ValueError(
                f"actions 宽度 {actions.shape[1]} 与 config 推断 action_dim "
                f"{action_dim}（n_sources={n_sources} × n_zones={n_zones}）不一致"
            )
        if state_dim != states.shape[1]:
            raise ValueError(
                f"states 宽度 {states.shape[1]} 与 state_dim {state_dim}"
                "（training.yaml resmlp.state_dim，推理侧 pad 口径）不一致"
            )
        dataset = TensorDataset(
            torch.from_numpy(np.asarray(states, dtype=np.float32)),
            torch.from_numpy(np.asarray(actions, dtype=np.float32)),
        )
    else:
        dataset = _synthetic_mpc_data(
            n_samples=n_samples,
            state_dim=state_dim,
            action_dim=action_dim,
            seed=seed,
        )
    # Train/val split (90/10)
    n_train = int(0.9 * len(dataset))
    train_set, val_set = random_split(dataset, [n_train, len(dataset) - n_train])
    train_loader = DataLoader(train_set, batch_size=resmlp_cfg["batch_size"], shuffle=True)
    val_loader = DataLoader(val_set, batch_size=resmlp_cfg["batch_size"])

    # ── 4. Build model ──
    model = _ResMLPModel(
        state_dim=state_dim,
        action_dim=action_dim,
        hidden_dim=resmlp_cfg["hidden_dim"],
        n_blocks=resmlp_cfg["n_residual_blocks"],
        dropout=resmlp_cfg["dropout"],
    )
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=resmlp_cfg["learning_rate"],
        weight_decay=resmlp_cfg["weight_decay"],
    )

    def loss_fn(pred: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
        return _resmlp_loss(pred, target, lambda_bal=resmlp_cfg["lambda_balance"])

    # ── 5. Train ──
    # GPU 加速（CUDA 可用时自动使用，否则回退 CPU）
    _device = "cuda" if torch.cuda.is_available() else "cpu"
    loop = _TrainingLoop(model, optimizer, loss_fn, device=_device)
    history = loop.fit(
        train_loader,
        val_loader,
        epochs=epochs,
        patience=resmlp_cfg["early_stopping_patience"],
        gradient_clip=resmlp_cfg["gradient_clip_val"],
    )

    # ── 6. Export ONNX ──
    _export_resmlp_onnx(model, state_dim, output_path, source_ids=source_ids, zone_ids=zone_ids)
    logger.info("ResMLP ONNX exported to %s", output_path)
    return history
