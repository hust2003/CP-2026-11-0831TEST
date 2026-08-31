"""域内化 NN 重训 — 虚拟档修复后口径（TFT 负荷预测 + ResMLP 策略 BC）。

阶段 2 落地：旧模型用修复前需求口径的合成数据训练，虚拟档 NN 推理
域外失败/劣化。本脚本用虚拟档的**当前（修复后）** config/weather/demand
重训两个模型，训练数据与闭环推理输入同源同口径：

- TFT（``load_forecast.onnx``）：
  - 时序来自 ``assemble_closed_loop_inputs`` 同路径的修复后需求
    （``generate_demand_profiles`` 供热分支 + building_stats zone 聚合）
    与档位实际季节天气；目标 = 逐时 zone 需求之和 [MW]。
  - 关闭 PF reals 标准化（``scalers={name: None}``）+ 显式
    ``TorchNormalizer(method="standard")``——闭环推理
    ``LoadForecasterTFT.predict`` 喂原始值，训练侧必须同口径；
    归一化参数经 ``_normalizer_params`` 落入 ONNX metadata 供反归一化。
- ResMLP（``mpc_policy.onnx``）：
  - (state, action) 来自 **LP 模式闭环 rollout**（多窗口覆盖全季），
    state 按 ``MPCPolicy.predict`` 口径拼装 pad 到 80
    ``concat([T_indoor, soc, T_out_recent(72)])``，action = LP 首小时
    dispatch 按 ``config.technologies.sources × spatial.zones`` 展平。
  - 行为克隆（MSE + 非负惩罚），配置一致由 ``training.yaml`` 驱动。

用法::

    uv run python scripts/retrain_mpc_domain.py                      # 全流程
    uv run python scripts/retrain_mpc_domain.py --skip-collect       # 复用 rollout npz
    uv run python scripts/retrain_mpc_domain.py --skip-train         # 只跑 sanity

输出: ``data/derived/nn_retrain/``（rollout npz + 两模型训练历史 + sanity
json）；模型写入 ``models/load_forecast.onnx`` / ``models/mpc_policy.onnx``
（gitignored，不提交）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import time
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from contracts import ScenarioModel, load_techno_economic, scenario_to_config  # noqa: E402
from orchestration.backends.thermasim import ThermasimBackend  # noqa: E402
from orchestration.core.assemble import (  # noqa: E402
    ClosedLoopInputs,
    _load_investment_capacities,
    assemble_closed_loop_inputs,
    shifted_weather_profile,
)
from orchestration.core.closed_loop import run_mpc_closed_loop  # noqa: E402
from thermanexus.control.mpc import MPCController, MPCState  # noqa: E402
from thermanexus.data.paths import scenario_path  # noqa: E402

logger = logging.getLogger(__name__)

PAST_WINDOW = 72  # TFT 编码器窗口（与 planning._mpc_windows()[0] 对齐）
HORIZON = 48  # MPC 控制时域
STATE_DIM = 80  # training.yaml resmlp.state_dim（推理侧 pad 口径）

# 域内训练关闭标准化的 reals（目标 load_MW 由 target_normalizer 处理，
# 不能出现在 scalers 中——PF 断言）
_NO_SCALE_REALS = (
    "encoder_length",
    "hour_sin",
    "hour_cos",
    "weekday",
    "holiday",
    "temp_C",
    "occupancy",
)


def _build_full_model_input(
    scenario_id: str,
) -> tuple[Any, Any, Any, np.ndarray]:
    """全季节 ModelInput + weather + config + 聚合 occupancy（镜像
    assemble_closed_loop_inputs 供热分支；脚本需要未切片全时序用于
    TFT 时序与任意窗口切片）。

    Returns
    -------
    tuple
        ``(config, weather, model_input, aggregate_occupancy)``。
        ``aggregate_occupancy`` 为 [T] 面积加权 occupancy [0,1]——
        TFT 训练/推理时作为 known real 传入（occupancy 是需求的主要
        驱动因子，模型当前看不到 → 退化为常数预测）。
    """
    import json as _json

    from thermanexus.data.demand import (
        compute_aggregate_occupancy,
        generate_demand_profiles,
    )
    from thermanexus.data.pipeline import assemble_model_input
    from thermanexus.data.station_registry import station_to_latlon
    from thermanexus.data.weather import load_weather

    path = scenario_path(scenario_id)
    scenario = ScenarioModel.model_validate(_json.loads(path.read_text(encoding="utf-8")))
    tech_econ = load_techno_economic()
    config = scenario_to_config(scenario, tech_econ)

    station_id = config.meta.station_id
    resolved = station_to_latlon(station_id)
    lat, lon = resolved if resolved else (40.0, 116.0)

    weather = load_weather(
        lat=lat,
        lon=lon,
        year=getattr(config.temporal, "year", 2023),
        season_start=config.temporal.heating_season.start,
        season_end=config.temporal.heating_season.end,
        full_year=False,
    )
    demand_dict = generate_demand_profiles(
        zones=config.spatial.zones,
        T_out=weather.T_out,
        I_solar=weather.GHI,
        T_indoor=config.comfort.T_max,
        # 2026-08-16 P1-1 供热口径：采暖集 zone 聚合覆盖 archetype（与
        # assemble_closed_loop_inputs 同源同式）
        building_stats=config.building_stats,
    )
    model_input = assemble_model_input(config, weather, demand_dict, None, cooling_mask=None)
    agg_occ = compute_aggregate_occupancy(zones=config.spatial.zones, T_out=weather.T_out)
    return config, weather, model_input, agg_occ


def _windows_for(season_len: int, n_windows: int, n_steps: int) -> list[int]:
    """全季均匀分布的窗口起点（要求 w + n_steps + horizon <= T）。"""
    last_start = season_len - n_steps - HORIZON
    if n_windows <= 1:
        return [0]
    step = max(last_start // (n_windows - 1), 1)
    return [i * step for i in range(n_windows)]


def _tft_dataframe(
    scenarios: list[str],
    target: str = "demand",
    include_occupancy: bool = True,
) -> Any:
    """修复后 demand + 实际季节 weather → TFT 训练时序（多档拼接单组）。

    ``target="demand"``：目标 = 修复后逐时 zone 需求之和 [MW]（任务口径）。
    ``target="est_load"``：目标 = 闭环推理 ``_estimate_past_load`` 同式的
    估计负荷 ``max(20 - T_out, 0) × 10``——encoder 输入与训练目标同源同
    口径（推理侧喂 est_load，训练侧必须同分布；demand 目标在推理侧
    encoder 尺度错位，实测预测退化为常数）。

    ``include_occupancy=True``：写入面积加权聚合 occupancy [0,1] 列
    （作为 TFT known real）。occupancy 是需求的主要驱动因子（内热项
    ``× occupancy``），模型当前看不到 → 退化为常数预测（虚拟场景 ~2×
    高估）。加 occupancy 后模型可学习"occupancy 模式 × 温度 → 需求"映射。
    """
    import pandas as pd

    rows: list[dict[str, Any]] = []
    offset = 0
    for sid in scenarios:
        config, weather, mi, agg_occ = _build_full_model_input(sid)
        n_ts = mi.n_timesteps
        demand = mi.demand  # [T, Z] MW
        assert demand.shape[0] == n_ts, f"{sid}: demand T={demand.shape[0]} != {n_ts}"
        assert len(agg_occ) == n_ts, (
            f"{sid}: aggregate_occupancy len={len(agg_occ)} != {n_ts}"
        )
        for t in range(n_ts):
            wd = weather.timestamps[t].weekday()
            if target == "est_load":
                load = float(np.maximum(20.0 - float(weather.T_out[t]), 0.0) * 10.0)
            else:
                load = float(demand[t].sum())
            row: dict[str, Any] = {
                # PF 要求 time_idx 为整数（连续时间索引）
                "time_idx": offset + t,
                "load_MW": load,
                "temp_C": float(weather.T_out[t]),
                "hour_sin": float(np.sin(2 * np.pi * (t % 24) / 24)),
                "hour_cos": float(np.cos(2 * np.pi * (t % 24) / 24)),
                "weekday": float(wd),
                "holiday": float(1.0 if wd >= 5 else 0.0),
                "group_id": "zone_0",
            }
            if include_occupancy:
                row["occupancy"] = float(agg_occ[t])
            rows.append(row)
        offset += n_ts
        if target == "demand":
            tgt_mean = float(demand.sum(axis=1).mean())
        else:
            tgt_mean = float(
                np.maximum(20.0 - np.asarray(weather.T_out), 0.0).mean() * 10.0
            )
        print(f"  [tft-data] {sid}: T={n_ts}h, {target} mean={tgt_mean:.2f} MW")
    return pd.DataFrame(rows)


async def _collect_rollouts(
    scenario_id: str, windows: list[int], n_steps: int
) -> list[tuple[MPCState, dict[str, dict[str, float]]]]:
    """LP 模式闭环 rollout（指定窗口起点），记录每步 (state, dispatch)。"""
    import json as _json

    path = scenario_path(scenario_id)
    scenario = ScenarioModel.model_validate(_json.loads(path.read_text(encoding="utf-8")))
    base = assemble_closed_loop_inputs(
        scenario_id, n_steps=n_steps, horizon=HORIZON, past_window=PAST_WINDOW,
        window="heating",
    )
    weather = base.weather
    assert weather is not None, "assemble_closed_loop_inputs 必须返回全季天气"
    _, _, mi_full, _ = _build_full_model_input(scenario_id)
    capacities = _load_investment_capacities(path.parent / "results", scenario_id)
    if capacities is None:
        logger.warning("%s: 无投资解容量（回退无界 1e9）", scenario_id)

    backend = ThermasimBackend()
    records: list[tuple[MPCState, dict[str, dict[str, float]]]] = []
    t0 = time.perf_counter()
    for w in windows:
        model_inputs = [mi_full.slice_time(w + t, w + t + HORIZON) for t in range(n_steps)]
        inputs_w = ClosedLoopInputs(
            config=base.config,
            model_inputs=model_inputs,
            zone_ids=base.zone_ids,
            storage_ids=base.storage_ids,
            weather_profile=shifted_weather_profile(weather, n_steps, window_start=w),
            n_steps_capped=n_steps,
            horizon=HORIZON,
            t_min=base.t_min,
            t_max=base.t_max,
            t_out_recent=list(weather.T_out[:PAST_WINDOW]),
            weather=weather,
            window_start=w,
            window="heating",
        )
        controller = MPCController(config=base.config, mode="lp", capacities=capacities)
        rec: list[tuple[MPCState, dict[str, dict[str, float]]]] = []
        orig_step = controller.step

        def wrap(
            state: MPCState,
            t: int,
            model_input: Any = None,
            weather: Any = None,
            _orig: Any = orig_step,
            _rec: Any = rec,
        ) -> Any:
            res = _orig(state, t, model_input=model_input, weather=weather)
            _rec.append((deepcopy(state), deepcopy(res.dispatch)))
            return res

        controller.step = wrap  # type: ignore[method-assign]
        initial_state = MPCState(
            T_indoor=[0.5 * (base.t_min + base.t_max)] * len(base.zone_ids),
            soc=[0.0] * len(base.storage_ids),
            T_out_recent=list(weather.T_out[:PAST_WINDOW]),
        )
        try:
            await run_mpc_closed_loop(
                controller,
                backend,
                city=scenario.meta.name,
                scenario_id=scenario_id,
                initial_state=initial_state,
                inputs=inputs_w,
                weather_forecaster=None,
            )
        except RuntimeError as exc:
            # LP-sim 漂移发散（供热闭环既有问题：LP 计划依赖未执行的储热/
            # 幻影容量，长窗口尾部可恢复性失效）——保留已收集步，跳过本窗口
            # 尾部（BC 训练目标用 LP 可行段即可，漂移段本来就不该学）。
            logger.warning(
                "%s window_start=%d 第 %d 步闭环失败（%s）——保留 %d 步",
                scenario_id, w, len(rec) + 1, str(exc)[:60], len(rec),
            )
        records.extend(rec)
        print(
            f"  [rollout] {scenario_id} window_start={w}: {len(rec)} 步 OK"
            f"（累计 {time.perf_counter() - t0:.0f}s）"
        )
    return records


def _state_vector(state: MPCState) -> np.ndarray:
    """按 MPCPolicy.predict 口径拼装：concat([T_indoor, soc, T_out_recent])
    → pad/截断到 STATE_DIM（与 train.py 推理侧逐字节同式）。"""
    vec = np.concatenate(
        [
            np.asarray(state.T_indoor, dtype=np.float32),
            np.asarray(state.soc, dtype=np.float32),
            np.asarray(state.T_out_recent, dtype=np.float32),
        ]
    )
    if len(vec) < STATE_DIM:
        vec = np.pad(vec, (0, STATE_DIM - len(vec)))
    elif len(vec) > STATE_DIM:
        vec = vec[:STATE_DIM]
    return vec


def _action_vector(
    dispatch: dict[str, dict[str, float]],
    sources: list[str],
    zones: list[str],
) -> np.ndarray:
    """LP 首小时 dispatch → 动作向量（source × zone 展平，与 MPCPolicy
    predict 解包顺序一致）。"""
    act = np.zeros(len(sources) * len(zones), dtype=np.float32)
    for i, src in enumerate(sources):
        for j, z in enumerate(zones):
            act[i * len(zones) + j] = float(dispatch.get(src, {}).get(z, 0.0))
    return act


def _augment(
    states: np.ndarray, actions: np.ndarray, n_zones: int, n_soc: int, n_copies: int
) -> tuple[np.ndarray, np.ndarray]:
    """小幅状态扰动增强（T_indoor ±0.3K、soc ±0.02；动作不变）。

    扰动仅作用于闭环中实际时变的部分（室内温度与储荷），T_out_recent 是
    场景常量不扰。n_copies=1 时不增强。
    """
    if n_copies <= 1:
        return states, actions
    rng = np.random.default_rng(42)
    parts = [states]
    for _ in range(n_copies - 1):
        noisy = states.copy()
        noisy[:, :n_zones] += rng.normal(0, 0.3, (states.shape[0], n_zones))
        noisy[:, n_zones : n_zones + n_soc] += rng.normal(0, 0.02, (states.shape[0], n_soc))
        parts.append(noisy)
    return np.concatenate(parts, axis=0), np.concatenate([actions] * n_copies, axis=0)


def _train_tft(
    df: Any, epochs: int, output_path: Path, config: Any, model_input: Any
) -> dict[str, list[float]]:
    """域内 TFT 训练（原始 reals + TorchNormalizer + val_loss 记录）。"""
    import lightning.pytorch as pl
    from pytorch_forecasting.data.encoders import TorchNormalizer

    from thermanexus.control.forecast import train_tft

    val_loss: list[float] = []

    class _ValLossRecorder(pl.Callback):
        def on_validation_epoch_end(self, trainer: Any, pl_module: Any) -> None:
            v = trainer.callback_metrics.get("val_loss")
            if v is not None:
                val_loss.append(float(v))

    t0 = time.perf_counter()
    train_tft(
        config,
        model_input,
        str(output_path),
        epochs=epochs,
        df=df,
        target_normalizer=TorchNormalizer(method="standard"),
        scalers=dict.fromkeys(_NO_SCALE_REALS),
        callbacks=[_ValLossRecorder()],
    )
    print(f"  [tft] 训练完成：{epochs} epoch 上限，{time.perf_counter() - t0:.0f}s")
    return {"val_loss": val_loss}


def _train_policy(
    config: Any,
    states: np.ndarray,
    actions: np.ndarray,
    epochs: int,
    output_path: Path,
) -> dict[str, list[float]]:
    """域内 ResMLP BC 训练（LP rollout 数据）。"""
    from thermanexus.control.train import train_mpc_policy

    t0 = time.perf_counter()
    history = train_mpc_policy(
        config,
        output_path=str(output_path),
        epochs=epochs,
        states=states,
        actions=actions,
    )
    print(f"  [resmlp] 训练完成：{len(history['train_loss'])} epoch，"
          f"{time.perf_counter() - t0:.0f}s")
    return history


def _sanity_tft(model_path: Path, scenarios: list[str]) -> dict[str, Any]:
    """离线推理 sanity：inference-exact 特征装配（weekday/holiday=0，
    past_load 用 _estimate_past_load 同式 max(20-T_out,0)×10，decoder 填
    未来气温）→ P50 对比两组真值（48h 窗口，季末留 margin）：修复后
    demand 与 est_load（闭环推理侧"测量负荷"口径）。"""
    from thermanexus.control.forecast import LoadForecasterTFT

    forecaster = LoadForecasterTFT(str(model_path))
    out: dict[str, Any] = {}
    for sid in scenarios:
        config, weather, mi, _ = _build_full_model_input(sid)
        n_ts = mi.n_timesteps
        t_val = n_ts - PAST_WINDOW - HORIZON - 24  # 季末前留 margin
        past_temp = np.asarray(weather.T_out[t_val : t_val + PAST_WINDOW], np.float32)
        past_load = np.maximum(20.0 - past_temp, 0.0) * 10.0
        features = {
            "hour": np.arange(PAST_WINDOW) % 24,
            "weekday": np.zeros(PAST_WINDOW, dtype=np.int64),
            "holiday": np.zeros(PAST_WINDOW, dtype=np.int64),
        }
        future_temp = np.asarray(
            weather.T_out[t_val + PAST_WINDOW : t_val + PAST_WINDOW + HORIZON], np.float32
        )
        q = forecaster.predict(past_load, past_temp, features, future_temp=future_temp)
        f_slice = slice(t_val + PAST_WINDOW, t_val + PAST_WINDOW + HORIZON)
        truth_demand = mi.demand[f_slice].sum(axis=1)
        truth_est = np.maximum(
            20.0 - np.asarray(weather.T_out[f_slice], np.float32), 0.0
        ) * 10.0
        mae_d = float(np.abs(q.P50 - truth_demand).mean())
        _denom = max(float(truth_demand.mean()), 1e-6)
        mape_d = float(np.abs(q.P50 - truth_demand).mean() / _denom * 100.0)
        mae_e = float(np.abs(q.P50 - truth_est).mean())
        _denom_e = max(float(truth_est.mean()), 1e-6)
        mape_e = float(np.abs(q.P50 - truth_est).mean() / _denom_e * 100.0)
        out[sid] = {
            "t_val": t_val,
            "forecast_mean_mw": float(q.P50.mean()),
            "demand_truth_mean_mw": float(truth_demand.mean()),
            "demand_mae_mw": round(mae_d, 3),
            "demand_mape_pct": round(mape_d, 1),
            "est_load_truth_mean_mw": float(truth_est.mean()),
            "est_load_mae_mw": round(mae_e, 3),
            "est_load_mape_pct": round(mape_e, 1),
            "denormalize": forecaster._denormalize,
        }
        print(
            f"  [sanity-tft] {sid}: P50 mean={q.P50.mean():.1f} MW"
            f" | vs demand MAE={mae_d:.2f} MW ({mape_d:.1f}%)"
            f" | vs est_load MAE={mae_e:.2f} MW ({mape_e:.1f}%)"
        )
    return out


def _sanity_policy(
    model_path: Path,
    states: np.ndarray,
    actions: np.ndarray,
    n_zones: int,
) -> dict[str, Any]:
    """离线策略 sanity：网络输出 vs LP 目标动作（逐 zone MAE）+ 非负性。"""
    from thermanexus.control.train import MPCPolicy

    policy = MPCPolicy(str(model_path))
    n = min(states.shape[0], 200)
    preds = np.stack(
        [
            np.array(
                [
                    policy.predict(
                        {
                            "T_indoor": [float(v) for v in states[i][:n_zones]],
                            "soc": [float(v) for v in states[i][n_zones : n_zones + 2]],
                            "T_out_recent": [
                                float(v) for v in states[i][n_zones + 2 : n_zones + 2 + 72]
                            ],
                        }
                    )
                    .get(src, {})
                    .get(zone, 0.0)
                    for src in policy.source_ids
                    for zone in policy.zone_ids
                ],
                dtype=np.float32,
            )
            for i in range(n)
        ]
    )
    per_zone_mae = np.abs(preds - actions[:n]).mean(axis=0)
    total_mae = float(np.abs(preds - actions[:n]).mean())
    neg_frac = float((preds < 0).mean())
    out = {
        "n_checked": n,
        "total_mae_mw": round(total_mae, 3),
        "per_zone_mae_mw": [round(float(v), 3) for v in per_zone_mae],
        "neg_frac": round(neg_frac, 4),
        "action_mean_mw": round(float(actions[:n].mean()), 3),
        "pred_mean_mw": round(float(preds.mean()), 3),
    }
    print(
        f"  [sanity-policy] {n} 样本：MAE={total_mae:.3f} MW"
        f"（目标均值 {actions[:n].mean():.1f}），负值占比 {neg_frac:.2%}"
    )
    return out


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--scenarios",
        default="virtual-smallcity-001,virtual-south-001,virtual-north-001",
        help="训练档位（逗号分隔）。默认三虚拟档——策略动作空间 = 源×区并集"
             "（north 的免费源 solar_thermal/water_source_hp 不在两小档动作"
             "空间内时 NN 无法利用免费能，north cost_diff 爆炸——实证 "
             "+8116%%）；TFT 保持两小档（负荷时序，与容量无关）",
    )
    parser.add_argument("--windows-per-city", type=int, default=6)
    parser.add_argument("--tft-epochs", type=int, default=80)
    parser.add_argument("--mpc-epochs", type=int, default=150)
    parser.add_argument("--augment", type=int, default=3, help="状态扰动增强份数（1=不增强）")
    parser.add_argument(
        "--tft-target",
        choices=("demand", "est_load"),
        default="demand",
        help="TFT 目标序列：demand=修复后需求之和（任务口径）；est_load=闭环"
             "推理 _estimate_past_load 同式估计负荷（encoder 同分布，域内一致）",
    )
    parser.add_argument("--models-dir", default="models")
    parser.add_argument("--out-dir", default="data/derived/nn_retrain")
    parser.add_argument("--skip-collect", action="store_true", help="复用已存 rollout npz")
    parser.add_argument("--tft-only", action="store_true", help="只重训 TFT（保留策略模型）")
    parser.add_argument("--policy-only", action="store_true", help="只重训策略（保留 TFT）")
    parser.add_argument("--skip-train", action="store_true", help="只跑 sanity（需已有模型）")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    models_dir = Path(args.models_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    t_start = time.perf_counter()

    # ── 0. 训练档结构（sources × zones 契约）──
    # 动作空间 = 各档源×区**并集**（以源/区最多的档为 metadata 基准；
    # 其余档的 dispatch 缺列补 0 目标）。2026-08-16 实证：只训两小档时
    # north 免费源（solar_thermal/water_source_hp）不在动作空间 → NN 无
    # 法利用免费能 → cost_diff +8116%。
    cfgs = [_build_full_model_input(s)[0] for s in scenarios]  # [0]=config, [3]=occ
    config0 = max(cfgs, key=lambda c: (len(c.technologies.sources), len(c.spatial.zones)))
    sources = list(config0.technologies.sources.keys())
    zones = [z.id for z in config0.spatial.zones]
    for sid, cfg in zip(scenarios, cfgs, strict=True):
        assert set(cfg.technologies.sources) <= set(sources), f"{sid} 源超出并集"
        assert {z.id for z in cfg.spatial.zones} <= set(zones), f"{sid} 区超出并集"
    print(
        f"== 域内重训开始：scenarios={scenarios} sources={sources} zones={zones}"
        f"（{len(sources)}×{len(zones)}={len(sources) * len(zones)} 动作维）"
    )

    # ── 1. TFT 时序 + 策略 rollout 收集 ──
    npz_path = out_dir / "rollout_data.npz"
    if not args.skip_collect:
        print("== [1/4] 收集训练数据（TFT 时序 + LP 闭环 rollout）")
        df = _tft_dataframe(scenarios)
        all_records: list[tuple[MPCState, dict[str, dict[str, float]]]] = []
        for sid in scenarios:
            config, _, mi, _ = _build_full_model_input(sid)
            windows = _windows_for(mi.n_timesteps, args.windows_per_city, n_steps=48)
            print(f"  [rollout] {sid}: 窗口起点 {windows}")
            all_records += asyncio.run(_collect_rollouts(sid, windows, n_steps=48))

        states = np.stack([_state_vector(st) for st, _ in all_records])
        actions = np.stack(
            [_action_vector(dp, sources, zones) for _, dp in all_records]
        )
        # 增强（小扰动）
        n_zones_0 = len(zones)
        n_soc = len(config0.technologies.storage)
        states, actions = _augment(
            states, actions, n_zones_0, n_soc, n_copies=args.augment
        )
        np.savez_compressed(
            npz_path,
            states=states,
            actions=actions,
            sources=np.array(sources),
            zones=np.array(zones),
        )
        print(f"  [collect] {len(all_records)} 原始样本 → 增强后 {states.shape[0]} 样本"
              f"（{time.perf_counter() - t_start:.0f}s）")
    else:
        raw = np.load(npz_path)
        states, actions = raw["states"], raw["actions"]
        print(f"== [1/4] 复用 rollout npz：{states.shape[0]} 样本")

    # ── 2. TFT 训练 ──
    tft_path = models_dir / "load_forecast.onnx"
    tft_history: dict[str, list[float]] = {}
    if not args.skip_train and not args.policy_only:
        print(f"== [2/4] TFT 域内训练（target={args.tft_target}）")
        df = _tft_dataframe(scenarios, target=args.tft_target)
        cfg_tft, _, mi_tft, _ = _build_full_model_input(scenarios[0])
        tft_history = _train_tft(df, args.tft_epochs, tft_path, cfg_tft, mi_tft)
        with (out_dir / "history_tft.json").open("w", encoding="utf-8") as f:
            json.dump(tft_history, f, indent=2)
    else:
        print(f"== [2/4] 跳过训练（用现有 {tft_path}）")

    # ── 3. ResMLP 策略训练 ──
    policy_path = models_dir / "mpc_policy.onnx"
    policy_history: dict[str, list[float]] = {}
    if not args.skip_train and not args.tft_only:
        print("== [3/4] ResMLP 策略 BC 训练")
        policy_history = _train_policy(config0, states, actions, args.mpc_epochs, policy_path)
        with (out_dir / "history_resmlp.json").open("w", encoding="utf-8") as f:
            json.dump(policy_history, f, indent=2)
    else:
        print(f"== [3/4] 跳过策略训练（用现有 {policy_path}）")

    # ── 4. 离线 sanity ──
    print("== [4/4] 离线推理 sanity")
    sanity: dict[str, Any] = {}
    try:
        sanity["tft"] = _sanity_tft(tft_path, scenarios)
    except Exception as exc:  # noqa: BLE001 — sanity 不阻断报告
        sanity["tft"] = {"error": f"{type(exc).__name__}: {exc}"}
        print(f"  [sanity-tft] 失败：{exc}")
    try:
        sanity["policy"] = _sanity_policy(policy_path, states, actions, len(zones))
    except Exception as exc:  # noqa: BLE001
        sanity["policy"] = {"error": f"{type(exc).__name__}: {exc}"}
        print(f"  [sanity-policy] 失败：{exc}")

    # ONNX Runtime 可加载性（mpc_mode_compare 同源预检）
    try:
        import onnxruntime as ort

        for m in ("load_forecast.onnx", "mpc_policy.onnx"):
            ort.InferenceSession(str(models_dir / m))
        sanity["onnx_loadable"] = True
    except Exception as exc:  # noqa: BLE001
        sanity["onnx_loadable"] = False
        sanity["onnx_error"] = f"{type(exc).__name__}: {exc}"

    sanity["wall_total_s"] = round(time.perf_counter() - t_start, 1)
    with (out_dir / "sanity.json").open("w", encoding="utf-8") as f:
        json.dump(sanity, f, indent=2, ensure_ascii=False)
    print(f"== 完成：{sanity.get('wall_total_s')}s；sanity → {out_dir / 'sanity.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
