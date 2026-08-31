"""分段线性化约束工厂——5 个工具工厂，由其他约束工厂间接调用。

从 ``thermanexus.physics.piecewise`` 迁入。纯 Pyomo 约束构建——不包含
物理计算（物理计算保留在 physics/piecewise.py 的纯数据类中）。

所有工厂注册到 ``CONSTRAINT_REGISTRY``，作为工具工厂（不在
INVESTMENT_CONSTRAINTS / OPERATION_CONSTRAINTS 列表中直接激活，
而是由其他工厂作为子例程调用）。注册使它们可被独立测试和替换。
"""

import math

import pyomo.environ as pyo

from contracts import Config, ModelInput
from thermanexus.optimization.constraints._registry import register


@register("piecewise_1d")
def add_piecewise_1d_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """1D SOS2 约束——从 PiecewiseLinear1D 对象写入 Pyomo model。

    调用方式：由其他约束工厂（如 _supply_temp.py C6）在需要时调用。
    此工厂期望 model 上已有分段线性化所需的对象作为属性：
        model._pwl_1d_objects: list[PiecewiseLinear1D]
        model._pwl_1d_x_vars: list[pyo.Var]   # 输入变量
        model._pwl_1d_y_vars: list[pyo.Var]   # 输出变量
        model._pwl_1d_lambdas: list[list[pyo.Var]]  # SOS2 权重

    **λ-方法 vs SOS2 邻接（凸性分支）**：

    - ``pwl.convex == True``（λ-方法）：自由凸组合对**凸**函数等价于
      SOS2——只须 lam[i] >= 0 + Σlam = 1 + x/y 插值链接，**零二进制变量
      （纯 LP）**。凸函数断点弦位于函数上方，自由凸组合不会越段。
    - ``pwl.convex == False``（SOS2 邻接，S1 T4 spec §3.3 P1-1）：对凹
      成本（如管径 capex∝√w）自由 λ 给出端点弦下松弛——须显式加二进制
      段选择实现 SOS2 邻接语义：z_k ∈ {0,1}（k=0..n−2）、Σz=1、
      λ_0 ≤ z_0、λ_i ≤ z_{i−1}+z_i、λ_{n−1} ≤ z_{n−2}。2026-08-06 实测
      ``pyo.SOSConstraint`` + appsi_highs 抛 ``NotImplementedError``
      （Highs interface does not support SOS constraints），故用此等价形式
      （PiecewiseLinear1D 断点插值精确；含 SOS2 语义的模型为 MIP）。

    **模型类型说明**：仅含凸 PWL 时模型为纯 LP；含非凸 PWL 时引入
    二进制变量 z_k（整数变量规模 = Σ(n_k − 1)，n_k 为第 k 个非凸
    PiecewiseLinear1D 的断点数）。HiGHS 对中小规模 MIP（<100 二进制变量）
    求解性能与 LP 近似。

    **约束求解可见性修复（2026-08-06，M3 参考实现测试暴露的潜在缺陷）**：
    此前 sum/x/y 链接以裸比较表达式 setattr——Pyomo 存为普通数据属性
    （``EqualityExpression``），**求解器不可见**（仅 pyo.value 求值可用）。
    现显式 ``pyo.Constraint(expr=...)`` 包装——参考实现真正可解（零消费者
    无行为回归；测试 test_piecewise.py 的 M3 求解测试钉住）。
    """
    if not hasattr(model, "_pwl_1d_objects"):
        return
    for idx, (pwl, x_var, y_var, lam) in enumerate(
        zip(
            model._pwl_1d_objects,
            model._pwl_1d_x_vars,
            model._pwl_1d_y_vars,
            model._pwl_1d_lambdas, strict=False,
        )
    ):
        n = len(pwl.breakpoints)
        setattr(
            model,
            f"_pwl_1d_sum_{idx}",
            pyo.Constraint(expr=sum(lam[i] for i in range(n)) == 1.0),
        )
        # x / y 链接（λ 凸组合）：凸与非凸共用。
        setattr(
            model,
            f"_pwl_1d_x_{idx}",
            pyo.Constraint(
                expr=sum(
                    lam[i] * pwl.breakpoints[i] for i in range(n)
                )
                == x_var
            ),
        )
        setattr(
            model,
            f"_pwl_1d_y_{idx}",
            pyo.Constraint(
                expr=sum(lam[i] * pwl.values[i] for i in range(n))
                == y_var
            ),
        )
        if pwl.convex:
            # λ-方法（凸函数精确）：lam[i] >= 0 + Σlam = 1 + x/y 插值
            # 已完备——凸函数自由凸组合等价于 SOS2，零二进制变量（纯 LP）。
            # lam 定义域 NonNegativeReals 由调用方保证（测试显式设置、
            # 消费者工厂按凸标记设置）。
            continue
        # 非凸 → SOS2 邻接（二进制段选择；n ≥ 2 由 __post_init__ 保证）。
        z = pyo.Var(range(n - 1), domain=pyo.Binary)
        setattr(model, f"_pwl_1d_segment_{idx}", z)
        setattr(
            model,
            f"_pwl_1d_zsum_{idx}",
            pyo.Constraint(expr=sum(z[k] for k in range(n - 1)) == 1.0),
        )
        adjacency = pyo.ConstraintList()
        # 先挂到模型再填充：未构造的 ConstraintList 其内部索引集是
        # AbstractOrderedScalarSet，.add() 取 len() 会抛 RuntimeError。
        setattr(model, f"_pwl_1d_adjacency_{idx}", adjacency)
        adjacency.add(lam[0] <= z[0])
        for i in range(1, n - 1):
            adjacency.add(lam[i] <= z[i - 1] + z[i])
        adjacency.add(lam[n - 1] <= z[n - 2])


@register("piecewise_2d")
def add_piecewise_2d_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """2D SOS2 双线性网格约束。

    此工厂期望 model 上已有：
        model._pwl_2d_objects: list[PiecewiseLinear2D]
        model._pwl_2d_x_vars: list[pyo.Var]
        model._pwl_2d_y_vars: list[pyo.Var]
        model._pwl_2d_z_vars: list[pyo.Var]
        model._pwl_2d_lambdas: list[list[list[pyo.Var]]]  # [obj][i][j]

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_pwl_2d_objects`` 等属性方激活）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    if not hasattr(model, "_pwl_2d_objects"):
        return
    for idx, (pwl, x_var, y_var, z_var, lam) in enumerate(
        zip(
            model._pwl_2d_objects,
            model._pwl_2d_x_vars,
            model._pwl_2d_y_vars,
            model._pwl_2d_z_vars,
            model._pwl_2d_lambdas, strict=False,
        )
    ):
        nx, ny = pwl.nx, pwl.ny
        # 凸组合归一化：Σ_i Σ_j λ_{i,j} = 1。
        setattr(
            model,
            f"_pwl_2d_sum_{idx}",
            sum(sum(lam[i][j] for j in range(ny)) for i in range(nx)) == 1.0,
        )
        # x / y 断点插值：Σ λ·breakpoint = 变量值。
        setattr(
            model,
            f"_pwl_2d_x_{idx}",
            sum(sum(lam[i][j] * pwl.x_breakpoints[i] for j in range(ny)) for i in range(nx))
            == x_var,
        )
        setattr(
            model,
            f"_pwl_2d_y_{idx}",
            sum(sum(lam[i][j] * pwl.y_breakpoints[j] for j in range(ny)) for i in range(nx))
            == y_var,
        )
        # z 插值输出：Σ λ·z_values = 输出变量值。
        setattr(
            model,
            f"_pwl_2d_z_{idx}",
            sum(sum(lam[i][j] * pwl.z_values[i][j] for j in range(ny)) for i in range(nx))
            == z_var,
        )


@register("convex_hull")
def add_convex_hull_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """CHP 电-热可行域凸多边形约束。

    此工厂期望 model 上已有：
        model._convex_hulls: list[ConvexHull]
        model._chp_P_e: list[pyo.Var]   # 电出力变量
        model._chp_P_h: list[pyo.Var]   # 热出力变量

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_convex_hulls`` 等属性方激活）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    if not hasattr(model, "_convex_hulls"):
        return
    for hull_idx, (hull, P_e, P_h) in enumerate(
        zip(model._convex_hulls, model._chp_P_e, model._chp_P_h, strict=False)
    ):
        # 逐半平面写入凸包约束：A_k @ [P_e, P_h] ≤ b_k。
        for k, (row, rhs) in enumerate(zip(hull.A, hull.b, strict=False)):
            constraint = row[0] * P_e + row[1] * P_h <= rhs
            setattr(model, f"_chp_hull_{hull_idx}_{k}", constraint)


@register("segmented_pipe")
def add_segmented_pipe_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """分段管段热损约束。

    此工厂期望 model 上已有：
        model._segmented_pipes: list[SegmentedPipe]
        model._pipe_T_in: list[pyo.Var]
        model._pipe_T_out: list[pyo.Var]
        model._pipe_T_segments: list[list[pyo.Var]]  # [pipe][n_segments+1]

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_segmented_pipes`` 等属性方激活）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    if not hasattr(model, "_segmented_pipes"):
        return
    for p_idx, (pipe, T_in, T_out, T_seg) in enumerate(
        zip(
            model._segmented_pipes,
            model._pipe_T_in,
            model._pipe_T_out,
            model._pipe_T_segments, strict=False,
        )
    ):
        # 分段线性化沿程温降：每段长 L_seg，温降系数 α = 1 − exp(−k·L_seg)。
        L_seg = pipe.length_m / pipe.n_segments
        k_eff = pipe.heat_loss_coeff * L_seg
        alpha = 1.0 - math.exp(-k_eff) if k_eff > 1e-6 else k_eff
        # 逐段递推：T_{i+1} = T_i − α·(T_i − T_ground)（指数冷却离散化）。
        for i in range(pipe.n_segments):
            seg_constraint = (
                T_seg[i + 1]
                == T_seg[i] - alpha * (T_seg[i] - pipe.ground_temp)
            )
            setattr(model, f"_pipe_seg_{p_idx}_{i}", seg_constraint)
        # 进出口链接：T_in = 首段首温度，T_out = 末段末温度。
        setattr(model, f"_pipe_T_in_{p_idx}", T_in == T_seg[0])
        setattr(model, f"_pipe_T_out_{p_idx}", T_out == T_seg[-1])


@register("two_node_storage")
def add_two_node_storage_constraints(
    model: pyo.ConcreteModel, config: Config, model_input: ModelInput
) -> None:
    """双节点储热温度分层约束。

    此工厂期望 model 上已有：
        model._two_node_storages: list[TwoNodeStorage]
        model._storage_E: list[pyo.Var]
        model._storage_V_hot: list[pyo.Var]
        model._storage_V_cold: list[pyo.Var]

    Parameters
    ----------
    model : pyo.ConcreteModel
        基础模型（需含 ``_two_node_storages`` 等属性方激活）。
    config : Config
        场景配置（本约束不直接消费）。
    model_input : ModelInput
        时序数据（本约束不直接消费）。
    """
    if not hasattr(model, "_two_node_storages"):
        return
    rho_cp = 4.18  # MJ/(m³·K) for water
    for s_idx, (storage, E, V_hot, V_cold) in enumerate(
        zip(
            model._two_node_storages,
            model._storage_E,
            model._storage_V_hot,
            model._storage_V_cold, strict=False,
        )
    ):
        # 能量守恒：E = ρ·cp·(V_hot·T_hot + V_cold·T_cold)。
        setattr(
            model,
            f"_storage_energy_{s_idx}",
            rho_cp * (V_hot * storage.T_hot + V_cold * storage.T_cold) == E,
        )
        # 体积守恒：V_hot + V_cold = V_total（总容积恒定）。
        setattr(
            model,
            f"_storage_volume_{s_idx}",
            V_hot + V_cold == storage.V_total,
        )
