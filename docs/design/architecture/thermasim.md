# thermasim 仿真平台

> 拆分自 [architecture-overall.md](../architecture-overall.md)

thermasim 是独立于 thermanexus 的数据生成与仿真响应**纯库**（零 HTTP）。其架构在 [thermasim/CLAUDE.md](../../../thermasim/CLAUDE.md) 中独立记录，不在此复述。

核心要点：
- **双功能面**：离线产出传感器数据（采集/随机生成/实验场景）+ 在线接收 MPC 控制指令、按自身物理模型仿真响应
- **异构仿真验证**：内部使用 2R1C + 非线性管网水力学，与 thermanexus 的 1R1C + 分段线性化独立标定——仿真作为独立验证方
- **零交叉依赖**：thermasim 不 import thermanexus，双方仅通过 `contracts/` 共享 Pydantic 类型定义
- **MPC 闭环**：由 orchestration 进程内组合（零 HTTP）——MPC 控制器经 `orchestration/backends/thermasim.py` 直接驱动 `SimulationEngine` 推进状态，形成闭环验证；原 `/simulate/*` HTTP 端点已并入 orchestration/api（:8002）

详见 [归档 INSIGHTS §1](../../../docs/archived/insights-archive-20260731.md)「thermasim 双功能面」段落。
