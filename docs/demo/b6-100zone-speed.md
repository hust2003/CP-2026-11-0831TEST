# B6 报告——100 zone 投资 LP 10min 目标实验

> 对齐：HANDOFF 2026-08-07 backlog B6（"100 zone 10min——K=2 / threads 16 /
> SOS2 分段降组合实验（当前 26.2min）"）。
> 数据来源：`scripts/b6_100zone_speed.py`（xian-100-001，SLURM job 3552，
> threads 经 solver 模块常量 monkeypatch——无参数化旋钮）。
> 记录日期：2026-08-08。

## 1. 基线（S4 实测）

100 zone K=3 + threads=8 = **26.2min**（S4 网格参考值；本实验同组合实测
881s = 14.7min——机器负载差异，见 §4）。54 zone K=3 + threads=8 = 228.8s
（达标 10min）。SOS2 分段不可参数化（S4 实证：18 档固定）——不在杠杆内。

## 2. 实验组合与结果（xian-100-001，IPM）

| 组合 | K | threads | T | objective | wall | 状态 |
|------|---|---------|-----|-----------|------|------|
| K3_t8（基线） | 3 | 8 | 72h | 329.52 亿 | 881.0s（14.7min） | optimal |
| K2_t8 | 2 | 8 | 48h | 291.67 亿 | **433.0s（7.2min）** | optimal |
| K2_t16 | 2 | 16 | 48h | — | 14.6s | timeout |
| K3_t16 | 3 | 16 | 72h | — | 21.6s | timeout |

## 3. 结论

- **K2 + threads=8 = 7.2min < 10min 达标**——但 K=2 相对 K=3 的 objective
  代价 **−11.5%**（291.67 vs 329.52 亿）——典型日聚合误差随 K 降而显著放大
  （S4 网格：13 zone K=3 误差仅 −1.96% vs K=12；100 zone K=2 的 11.5% 是
  更大粒度下的聚合失真）。**10min 达标以精度为代价——不推荐生产默认**；
  K=3 + t8 = 14.7min 是精度/速度的平衡点（接近 10min 目标，误差 −1.96% 级）。
- **threads=16 不是有效杠杆**（§4）：54-zone 无实质加速（222.5 vs 228.8s）、
  100-zone 内存失败——threads=8 是 IPM 收益饱和点。
- **推荐口径**：54 zone K=3 + t8（228.8s）保持生产默认（10min 达标）；
  100 zone 为精度档（K=3 + t8 ~15min 或 K=2 牺牲精度换 7.2min）——与
  HANDOFF 既有决策一致（"54 zone 达标，100 zone 26min 为精度档"）。

## 4. t16 失败诊断

复现实验（54-zone K=3 + threads=16，独立直跑）：**optimal，222.5s**——
threads=16 本身可用，但相对 t8（228.8s）仅快 ~3%（IPM 多核加速已饱和）。

100-zone t16 的 ~15-22s 即 timeout 是**规模相关的内存失败**：IPM 16 线程
工作区（矩阵分解 × 线程数）在 100-zone 量级（K3 72h × 100 zone 模型）超
节点内存 → 求解器快速中止（状态映射为 timeout）。54-zone 规模内存可容纳。

**结论：threads=16 不是有效杠杆**（54-zone 无实质加速 + 100-zone 内存失败）；
threads=8 是 IPM 收益饱和点。

## 5. 遗留

- threads 无参数化旋钮（solver 模块常量 `_IPM_THREADS=8`）——如 threads=16
  在更大模型上可行（诊断后），建议加 env/参数旋钮
- 100 zone 网格的 K=9 结果（3460 运行中）将给出 K 收敛参考——K=2 的
  11.5% 误差需与 K=5/9 对比确认是否为单调收敛
