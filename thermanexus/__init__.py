"""ThermaNexus: 城镇供热源荷匹配与规划寻优核心库。

分层依赖（自上而下）：
    contracts/    共享数据契约（零内部依赖，thermanexus + thermasim 共用）
    physics/      物理组件模型（仅依赖 contracts/）
    data/         数据管线（依赖 physics/ + contracts/）
    analysis/     后处理分析（依赖 contracts/）
    optimization/ LP 模型构建（依赖 contracts/ + physics/）
    control/      MPC 控制器（依赖 optimization/ + physics/ + contracts/）

当前已实现：
    from thermanexus.physics import BuildingParams, Building1R1C, ARCHETYPES
    from thermanexus.physics import (
        PiecewiseLinear1D, PiecewiseLinear2D, ConvexHull,
        SegmentedPipe, TwoNodeStorage,
    )
    from thermanexus.analysis import knee_point
"""
