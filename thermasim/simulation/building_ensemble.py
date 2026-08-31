"""向量化建筑热模型 —— 每栋楼独立 2R1C，全部作为 numpy 向量一齐步进。

替代 ``BuildingCluster`` 的 per-archetype 聚合模型。``BuildingCluster``
把多栋楼按 archetype 归并成少量 (archetype, orientation) 代表模型；
``BuildingEnsemble`` 保留每栋楼的独立围护结构参数，以 numpy 数组
形式批量步进，既更物理忠实，又避免 Python 层逐栋循环。

热力学拓扑（2R1C，与 ``BuildingCluster`` / ``RCNetwork`` 一致）：

    ── T_indoor (node 0, C=c_air) ──r_indoor_env── T_envelope (node 1, C=c_envelope)
         │ r_inf                                     │ r_env_out
         └────────────── T_amb ───────────────────────┘

    内热源 Q_int + 太阳辐射 (solar_base·GHI·orient) + 散热器供热 Q_supply
    一并注入 node 0。

    制冷（2026-08-12 spec §5.1）：直供/放冷为负热注入 node 0
    （C_air·dT/dt = ... − Q_cool）；充冷只进蓄冷，每栋 SOC 与 2R1C
    状态并行推进（``cold_storage_soc``）。

步进用显式 Euler（dt = 5 min，建筑时间常数 τ ~ 3 h，dt/τ ≈ 0.03，稳定）。
"""

from __future__ import annotations

import numpy as np

from contracts.schedule import WEEKEND_FACTOR, dhw_hourly_factor, occupancy_curve
from contracts.sim_spec import (
    _ORIENT_FACTORS,
    BuildingSpec,
    RCParams,
    envelope_to_rc,
)

# 太阳得热综合遮阳系数（2026-08-05 标定）。
# 物理依据：SHGC 是玻璃中心值，有效太阳得热 = 窗面积 × SHGC × 综合遮阳
# 系数（窗框 ~0.85 × 积尘 ~0.95 × 部分内遮阳/建筑互遮挡）。AShRAE /
# GB 50176 冬季设计取 0.7-0.8，此处取 0.75。旧模型按裸玻璃满辐射计，
# 自由运行（零供热）平衡温度中太阳贡献虚高 ~30%（西安实测均值
# ~10.8 W/m² 地面积——在规范 0-100 W/m² 量级内但偏高）。
_SOLAR_EFFECTIVE_FACTOR: float = 0.75

# 制冷能力建筑类型（spec §1.3 资格集）：住宅无分体空调不在网。
# 2026-08-12 数据实证：wuhan 39,465 栋 commercial/public/industrial 仅
# 420 栋采暖（~2%）——T9b 起成员语义 = 采暖 OR 制冷能力（见类 docstring）。
_COOLING_TYPES: frozenset[str] = frozenset({"commercial", "public", "industrial"})

# 制冷季通风折减系数（2026-08-14 制冷校准）——与 thermanexus
# ``data.demand._COOLING_ACH_FACTOR=0.4`` **同值同步**（thermasim 零
# thermanexus 依赖，常量复制 + 注释交叉引用）。LP 需求折减而 sim 2R1C
# 导纳全量通风 → LP 分派不足 → 闭环 T_indoor_cooling_mean 违例——两处
# 必须同口径。作用于 ``envelope_to_rc`` 的 g_inf（仅制冷能力建筑）。
_COOLING_ACH_FACTOR: float = 0.4


class BuildingEnsemble:
    """单节点下所有楼的向量化 2R1C。

    Parameters
    ----------
    buildings : list[BuildingSpec]
        该节点下的建筑清单（已过滤成员：``is_heated`` 或 ``building_type``
        ∈ {commercial, public, industrial}——制冷能力建筑）。

    成员语义（2026-08-12 数据实证）：原"仅采暖"过滤使南方城市制冷能力
    建筑几乎全部缺席 sim 集合（wuhan 39,465 栋 commercial/public/
    industrial 仅 420 栋采暖 ~2%），168h 制冷段闭环无响应。T9b 起成员 =
    采暖 OR 制冷能力；不采暖成员的供热路径归零（``emitter_UA=0``——无
    散热器，供热注入恒 0；回水温度路径 ``has_flow = Q_supply>0`` 自动
    排除）。制冷能力掩码（``_cooling_mask``）按 building_type 判定，不变。
    """

    def __init__(
        self,
        buildings: list[BuildingSpec],
        initial_cold_storage_mwh: float | None = None,
    ) -> None:
        """构造 ensemble。

        Parameters
        ----------
        buildings : list[BuildingSpec]
            该节点下的建筑清单（已过滤成员）。
        initial_cold_storage_mwh : float or None
            zone 级蓄冷初始 SOC [MWh 冷]（2026-08-14 制冷闭环口径）——
            按栋容量比例分配；None → 0（warm-up 零控制蓄冷不充放，
            既有行为）。闭环验收从投资解夏季段起点传入（运营稳态，
            非冷启动——否则 MPC pin 0 → 蓄冷永不使用 → 峰值小时容量
            缺口 → step fallback）。
        """
        members = [
            b for b in buildings
            if b.is_heated or b.building_type in _COOLING_TYPES
        ]
        self._n: int = len(members)

        # ---- 2026-08-10 spec：逐栋 schedule（occupancy/DHW 曲线重建）----
        # 只存 schedule_type + seed，曲线在调用时由 contracts.schedule
        # 确定性重建（同 seed 逐位相同，None → 类型级默认曲线）。
        # 三个字段必须在空集合提前 return 之前初始化——无采暖无冷却 zone
        # 的 ensemble 是空集合，occupancy_at / dhw_hourly_load_mw 仍会被
        # 引擎调用（review 修复：原定义在提前 return 之后 → AttributeError）。
        self._schedule_types: list[str] = []
        self._schedule_seeds: list[int | None] = []
        self._dhw_base_kW: list[float] = []

        # 曲线惰性缓存：(season, weekday) → (occupancy 矩阵 [N,24],
        # DHW 聚合向量 [24])。曲线只依赖 (stype, seed, season, weekday)，
        # 一次仿真内除 season 翻转外不变——每键只重建一次。无缓存时
        # occupancy_curve ~15µs、dhw_hourly_factor ~17µs/栋/次，54 万栋 ×
        # 288 步逐栋重建 = 数小时（review：性能不可用）。DHW 与 season
        # 无关，固定用 "winter" 键避免双季重复缓存。
        self._schedule_cache: dict[
            tuple[str, bool], tuple[np.ndarray, np.ndarray | None]
        ] = {}

        # ---- 制冷能力 + 蓄冷（spec §5.1，2026-08-12）----
        # 空集合分支同步初始化同名属性（长度 0）——无采暖无冷却 zone 的
        # ensemble 仍会被引擎访问 cold_storage_soc（occupancy_at 空集合先例）。
        self._cooling_mask = np.empty(0, dtype=bool)
        self._cs_capacity = np.empty(0, dtype=float)
        self._cs_power = np.empty(0, dtype=float)
        self._cs_rte = np.empty(0, dtype=float)
        self._cs_soc_arr = np.empty(0, dtype=float)
        self.cold_storage_soc: list[float] = []

        if self._n == 0:
            # 空集合：所有数组长度 0，step 直接返回零；
            # occupancy_at 返回 shape (0,)、dhw_hourly_load_mw 返回 zeros(24)
            self._c_air = np.empty(0)
            self._c_envelope = np.empty(0)
            self._r_inf = np.empty(0)
            self._r_env_out = np.empty(0)
            self._r_indoor_env = np.empty(0)
            self._solar_base = np.empty(0)
            self._Q_int = np.empty(0)
            self._emitter_UA = np.empty(0)
            self._m_dot_cp = np.empty(0)
            self._floor_area = np.empty(0)
            self._setpoint = np.empty(0)
            self._orient_factor = np.empty(0)
            self._T_indoor = np.empty(0)
            self._T_envelope = np.empty(0)
            return

        # 逐栋算 2R1C 参数——制冷能力建筑（commercial/public/industrial）
        # 的通风项按 _COOLING_ACH_FACTOR 折减（制冷运行等效 ACH；与
        # thermanexus 冷却需求同口径——LP-sim 对齐，见常量注释）。
        params: list[RCParams] = [
            envelope_to_rc(
                b,
                ach_factor=(
                    _COOLING_ACH_FACTOR
                    if b.building_type in _COOLING_TYPES
                    else 1.0
                ),
            )
            for b in members
        ]

        self._c_air = np.array([p.c_air for p in params])
        self._c_envelope = np.array([p.c_envelope for p in params])
        self._r_inf = np.array([p.r_inf for p in params])
        self._r_env_out = np.array([p.r_env_out for p in params])
        self._r_indoor_env = np.array([p.r_indoor_env for p in params])
        self._solar_base = np.array([p.solar_base for p in params])
        self._Q_int = np.array([p.Q_int for p in params])
        self._emitter_UA = np.array([p.emitter_UA for p in params])
        # 不采暖成员供热路径归零（T9b）：无散热器——供热注入恒 0；回水
        # 温度路径 has_flow = Q_supply>0 自动排除。采暖成员 emitter_UA
        # 不变（成员列表顺序与 heated 掩码逐位对应）。
        heated_mask = np.array([b.is_heated for b in members], dtype=bool)
        self._emitter_UA = np.where(heated_mask, self._emitter_UA, 0.0)
        self._m_dot_cp = np.array([p.m_dot_cp for p in params])

        # 逐栋面积/设定点（2026-08-13 修复：制冷按面积比例分配 + 自限钳制
        # 需要——成员顺序与 _cooling_mask 等一致；setpoint 来自
        # envelope_to_rc 返回的 RCParams）
        self._floor_area = np.array(
            [b.floor_area_m2 for b in members], dtype=float
        )
        self._setpoint = np.array([p.setpoint for p in params], dtype=float)

        # 制冷能力 + 蓄冷（spec §5.1）——逐栋，None → 零（None 语义同 tn_C）
        self._cooling_mask = np.array(
            [b.building_type in _COOLING_TYPES for b in members], dtype=bool
        )
        self._cs_capacity = np.array(
            [b.cold_storage_capacity_MWh or 0.0 for b in members], dtype=float
        )
        self._cs_power = np.array(
            [b.cold_storage_power_MW or 0.0 for b in members], dtype=float
        )
        self._cs_rte = np.array(
            [b.cold_storage_rte or 0.85 for b in members], dtype=float
        )
        self._cs_soc_arr = np.zeros(self._n, dtype=float)
        if (
            initial_cold_storage_mwh is not None
            and self._cs_capacity.sum() > 0.0
        ):
            # zone 级初始 SOC 按栋容量比例分配（口径：zone_cold_storage_MWh
            # 与逐栋容量同源聚合）；clip 防超容量。
            _frac = float(initial_cold_storage_mwh) / float(self._cs_capacity.sum())
            self._cs_soc_arr = np.clip(
                self._cs_capacity * _frac, 0.0, self._cs_capacity
            )
        self.cold_storage_soc = self._cs_soc_arr.tolist()

        # 朝向因子：building i 取 orientation[i % 4]
        n_orient = len(_ORIENT_FACTORS)
        self._orient_factor = np.array(
            [_ORIENT_FACTORS[i % n_orient] for i in range(self._n)]
        )

        # 初始室内温度 = 设定温度（setpoint 数组已在上面自 _setpoint 建好）
        self._T_indoor = self._setpoint.copy()
        self._T_envelope = self._setpoint.copy()

        # 逐栋填 schedule 元数据（列表已在空集合分支之前初始化）
        self._dhw_base_kW = [0.0] * self._n
        for i, b in enumerate(members):
            self._schedule_types.append(b.schedule_type)
            self._schedule_seeds.append(b.schedule_seed)
            if b.has_dhw and b.persons and b.dhw_unit_L_per_person_day:
                # 日平均小时热负荷 [kW]（§6.1 式 6-5，T=24h，tr=60，tl=5）
                self._dhw_base_kW[i] = (
                    0.001163 * b.persons * b.dhw_unit_L_per_person_day * 55.0 / 24.0
                )

    def reset_to_setpoint(self, setpoint_c: float | None = None) -> None:
        """室内/围护温度重置回设定值（2026-08-14 制冷闭环验收口径）。

        warm_up 72h 零控制自由运行使制冷季建筑漂到 ~33°C（停机平衡）；
        制冷验收的初始条件 = 运营状态（舒适带内）——warm_up 后钉回
        冷却设定点（handoff P1"初始 T 钉冷却设定点"），否则闭环每步
        都在"拉回"（C·ΔT 需求巨大 → 蓄冷耗尽后 step fallback）。
        默认 None → 建筑采暖设定点（_setpoint）；传冷却设定点（如 26）
        统一钉值（sim 建筑 setpoint 是采暖设定点 tn_C≈20——制冷验收
        目标 26）。
        """
        if setpoint_c is None:
            self._T_indoor = self._setpoint.copy()
            self._T_envelope = self._setpoint.copy()
        else:
            self._T_indoor = np.full(self._n, float(setpoint_c))
            self._T_envelope = np.full(self._n, float(setpoint_c))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def n_buildings(self) -> int:
        """本集合内的楼数。"""
        return self._n

    def occupancy_at(self, hour: int, season: str, weekday: bool) -> np.ndarray:
        """逐栋 occupancy 乘数（确定性重建，按 (season, weekday) 惰性缓存）。

        Parameters
        ----------
        hour : int
            一天内的小时索引（0-23，取模）。
        season : str
            ``"winter"`` 或 ``"summer"``。
        weekday : bool
            True=工作日，False=周末（周末按 ``WEEKEND_FACTOR`` 缩放）。

        Returns
        -------
        np.ndarray
            shape (N,) float，每栋楼的占用率乘数 ∈ [0,1]；空集合返回
            shape (0,)。
        """
        cache_key = (season, weekday)
        cached = self._schedule_cache.get(cache_key)
        if cached is None:
            # 首次访问该 (season, weekday)：整列重建 24h 矩阵，之后只切列
            occ_matrix = np.empty((self._n, 24))
            for i, (stype, seed) in enumerate(
                zip(self._schedule_types, self._schedule_seeds, strict=True)
            ):
                occ_matrix[i] = occupancy_curve(stype, season, weekday, seed)
            cached = (occ_matrix, None)
            self._schedule_cache[cache_key] = cached
        return cached[0][:, hour % 24]

    def dhw_hourly_load_mw(self, weekday: bool) -> np.ndarray:
        """24h DHW 小时负荷 [MW]（按 weekday 惰性缓存；周末缩放作用在日总量层）。

        周末缩放作用在日总量层（``WEEKEND_FACTOR``），曲线只改形状
        （Σ=24 守恒，spec §5）。DHW 曲线与 season 无关——缓存键固定
        ``("winter", weekday)`` 与 occupancy 共享缓存，避免双季重复重建。

        Parameters
        ----------
        weekday : bool
            True=工作日，False=周末（日总量按 ``WEEKEND_FACTOR`` 缩放）。

        Returns
        -------
        np.ndarray
            shape (24,) float，逐小时 DHW 负荷 [MW]；Σ = 当日 DHW 日能量
            [MW·h]；空集合返回 zeros(24)。
        """
        cache_key = ("winter", weekday)
        cached = self._schedule_cache.get(cache_key)
        if cached is not None and cached[1] is not None:
            return cached[1]

        hourly = np.zeros(24)
        for i, (stype, seed) in enumerate(
            zip(self._schedule_types, self._schedule_seeds, strict=True)
        ):
            base_kW = self._dhw_base_kW[i]
            if base_kW <= 0.0:
                continue
            factor = WEEKEND_FACTOR[stype] if not weekday else 1.0
            hourly += base_kW * factor * dhw_hourly_factor(stype, seed)
        hourly_mw = hourly / 1e3  # kW → MW

        if cached is None:
            # 无缓存项：occupancy 槽不能放空占位（occupancy_at 会读到垃圾）
            # ——顺带把 winter occupancy 矩阵也构建上（确定性，每键一次成本）
            occ_matrix = np.empty((self._n, 24))
            for i, (stype, seed) in enumerate(
                zip(self._schedule_types, self._schedule_seeds, strict=True)
            ):
                occ_matrix[i] = occupancy_curve(stype, "winter", weekday, seed)
            self._schedule_cache[cache_key] = (occ_matrix, hourly_mw)
        else:
            self._schedule_cache[cache_key] = (cached[0], hourly_mw)
        return hourly_mw

    def step(
        self,
        T_supply: float,
        T_amb: float,
        GHI: float,
        dt_h: float,
        commit: bool = True,
        occupancy: np.ndarray | None = None,
        cooling_direct_mw: float = 0.0,
        cooling_charge_mw: float = 0.0,
        cooling_discharge_mw: float = 0.0,
    ) -> dict[str, object]:
        """向量化步进（半隐式：线性 RC 耦合隐式，散热器非线性显式）。

        室内-围护结构耦合的特征时间常数可短至 ~100 s（``r_indoor_env``
        很小），显式 Euler 在 dt = 5 min 下会发散。把线性 2R1C 部分用
        隐式 Euler（无条件稳定），散热器 ``Q_supply = UA·max(0,ΔT)`` 的
        非线性部分用上一时刻温度显式求值。

        隐式步归结为对每栋楼解一个 2×2 线性系统，用闭式（Cramer 法则）
        向量化，无需 ``numpy.linalg.solve`` 的 Python 循环。

        ``commit=False`` 时仅用当前状态求值（不推进状态）——供引擎
        Gauss-Seidel 迭代做干跑评估，收敛后再以 ``commit=True`` 提交一次，
        保证每个引擎步只积分 dt 的真实物理时间（2026-08-05 标定：旧代码
        每次迭代都推进状态，引擎步实际积分 ~10·dt——闭环控制的 1h 调度
        被放大成 10h 注入，控制不可控）。

        Parameters
        ----------
        T_supply : float
            该节点的供水温度 [°C]。
        T_amb : float
            室外环境温度 [°C]。
        GHI : float
            水平面总辐射 [W/m2]。
        dt_h : float
            步长 [h]。
        commit : bool
            是否把求值结果提交为状态（默认 ``True``）。
        occupancy : np.ndarray | None
            逐栋占用率乘数 [0,1]（shape (N,)）。给定则缩放内热
            Q_int_eff = Q_int × occupancy（夜间低占用 → 内热低）；
            ``None``（默认）保持原恒定 Q_int（行为不变）。
        cooling_direct_mw : float
            直供制冷功率 [MW]（溴化锂 setpoint×COP 路由到 zone；默认 0）。
            仅作用于制冷能力建筑（``_cooling_mask``），负热注入室内空气节点。
        cooling_charge_mw : float
            蓄冷充冷功率 [MW]（正；SOC += charge×rte×dt，不直接作用室内；
            默认 0）。
        cooling_discharge_mw : float
            蓄冷放冷功率 [MW]（正；负热注入室内，与直供同通道；默认 0）。

        Returns
        -------
        dict
            ``T_indoor`` : np.ndarray[N]
                各楼室内温度 [°C]。
            ``T_indoor_cooling_mean`` : float
                制冷能力子集室内温度均值 [°C]（方案 A 2026-08-13：zone 观测
                = 制冷子集均值——未被不制冷住宅均值拖出舒适带）。无冷却成员
                时回退整体均值（纯采暖 zone 观测语义逐位不变）；空集合返回
                NaN（引擎在 len(T_indoor)==0 时跳过观测，不消费）。
            ``T_return`` : float
                流量加权回水温度 [°C]。
            ``Q_zone_mw`` : float
                总需热量 [MW]（散热器实际供热量之和）。

        蓄冷 SOC 不入返回 dict——经 ``cold_storage_soc`` 属性读取（引擎直接
        读属性聚合 zone SOC；``commit=False`` 干跑不推进 SOC）。
        """
        if self._n == 0:
            return {
                "T_indoor": np.empty(0),
                "T_indoor_cooling_mean": float("nan"),
                "T_indoor_heated_mean": float("nan"),
                "T_return": float(T_supply),
                "Q_zone_mw": 0.0,
            }

        dt_s = dt_h * 3600.0

        # 散热器供热（显式：用上一时刻 T_indoor）
        Q_supply = self._emitter_UA * np.maximum(
            0.0, T_supply - self._T_indoor
        )

        # 太阳辐射得热（含朝向因子与综合遮阳系数——见 _SOLAR_EFFECTIVE_FACTOR）
        solar = self._solar_base * GHI * self._orient_factor * _SOLAR_EFFECTIVE_FACTOR

        # ———— 半隐式 2R1C 求解 ——————————————————————————————
        # 线性系统  dT/dt = A·T + b，隐式 Euler: (I − dt·A)·T^{n+1} = T^n + dt·b
        #   A = [[−(g_conv+g_inf)/c_air,  g_conv/c_air],
        #        [ g_conv/c_envelope,  −(g_conv+g_env)/c_envelope]]
        #   b = [(Q_int+solar+Q_supply + g_inf·T_amb)/c_air,
        #        (g_env·T_amb)/c_envelope]
        #
        # 记 M = I − dt·A，求 T^{n+1} = M⁻¹·(T^n + dt·b)（2×2 闭式）。
        g_conv = 1.0 / self._r_indoor_env
        g_inf = 1.0 / self._r_inf
        g_env = 1.0 / self._r_env_out

        # 内热按 occupancy 缩放：低占用 → Q_int 按比例下降（时变内热）。
        # occupancy=None 时保持原恒定 Q_int（行为不变）。
        Q_int_eff = (
            self._Q_int * occupancy
            if occupancy is not None
            else self._Q_int
        )

        # 制冷通道（spec §5.1）：直供 + 放冷 = 负热注入室内空气节点（rhs_indoor
        # 减 Q_cool）；充冷只进蓄冷（SOC += charge·rte·dt），不直接作用室内。
        #
        # 分配口径（2026-08-13 修复：LP 需求模型按面积缩放，sim 分配须同口径；
        # 均分导致小建筑过冷崩坏——实测 -364°C）：直供/放冷按制冷能力建筑
        # 面积比例分配（cool_share）；充冷不进室内、不参与面积分配，沿用逐栋
        # 均分 + 蓄冷设备功率钳。
        #
        # 钳制顺序（直供/放冷）：① has_cs 蓄冷设备功率钳（仅蓄冷建筑有设备
        # 上限，越界饱和不抛异常——引擎"不阻塞演示"惯例；无蓄冷建筑 inf
        # 不钳）→ ② 逐栋自限钳（物理等价风扇盘管随 ΔT 自限）：冷却最多把
        # 建筑降到设定点。自限 = 瞬态项（热惯性降到设定点）+ 稳态增益项
        # （当前注入室内节点的全部热流——内热+太阳+渗透+围护对流，见
        # gain_i 与 rhs_indoor 的公共项）。只含瞬态项时上限 < 增益 → 均衡
        # 温度远高于舒适带（168h 验收实测：3 kW 增益 vs ~2 kW 自限 →
        # 57.7°C）；含增益后设定点处 limit = gain，冷却恰好抵消注入热流。
        # 无蓄冷建筑（composer 面积阈值下 4 字段全 None → power/capacity 全 0）
        # 无设备功率上限，靠 ② 防过冷；蓄冷通道因 capacity=0 自然无效（SOC
        # 恒 0）。自限的负作用：T_in ≤ 设定点时瞬态项钳到 0、仅增益项残留
        # （抵消注入热流、不把建筑推到设定点以下——"不把建筑降到设定点
        # 以下"语义保留，溴化锂巨量分派不再崩坏）。
        n_cool = max(int(self._cooling_mask.sum()), 1)
        has_cs = (self._cs_power > 0.0) & (self._cs_capacity > 0.0)
        cs_power_eff = np.where(has_cs, self._cs_power, np.inf)

        cool_area = np.where(self._cooling_mask, self._floor_area, 0.0)
        total_cool_area = float(cool_area.sum())
        cool_share = (
            cool_area / total_cool_area
            if total_cool_area > 0.0
            else np.zeros(self._n)
        )
        # ① has_cs 设备功率钳（MW → W，非制冷建筑 share=0 自然归零）
        Q_direct_i = np.minimum(
            cooling_direct_mw * 1e6 * cool_share, cs_power_eff * 1e6
        )
        Q_discharge_i = np.minimum(
            cooling_discharge_mw * 1e6 * cool_share, cs_power_eff * 1e6
        )
        # ② 逐栋自限钳（2026-08-13 二次修正）：冷却上限 = 瞬态项（热惯性降
        # 到设定点）+ 稳态增益项（当前注入热流——内热+太阳+渗透+围护对流）。
        # 只含瞬态项时上限 < 增益 → 均衡温度远高于舒适带（实测 57.7°C）。
        # 含增益后：建筑可被冷却到设定点并保持（设定点处 limit = gain）。
        gain_i = (
            Q_int_eff + solar + g_inf * (T_amb - self._T_indoor)
            + g_conv * (self._T_envelope - self._T_indoor)
        )
        limit = (
            np.maximum(0.0, self._T_indoor - self._setpoint) * self._c_air / dt_s
            + np.maximum(0.0, gain_i)
        )
        Q_direct_i = np.minimum(Q_direct_i, limit)
        Q_discharge_i = np.minimum(Q_discharge_i, limit)
        Q_cool = Q_direct_i + Q_discharge_i
        # 蓄冷 SOC 推进独立于室内钳制（② 只钳室内注入）：放冷 SOC 量用
        # ① 钳后 MW（面积比例口径）；充冷沿用均分 + ① 钳。
        discharge_i = np.minimum(cooling_discharge_mw * cool_share, cs_power_eff)
        charge_i = (
            np.minimum(cooling_charge_mw / n_cool, cs_power_eff) * self._cooling_mask
            if cooling_charge_mw > 0.0
            else np.zeros(self._n)
        )

        # M 的元素（每栋楼）
        m11 = 1.0 + dt_s * (g_conv + g_inf) / self._c_air
        m12 = -dt_s * g_conv / self._c_air
        m21 = -dt_s * g_conv / self._c_envelope
        m22 = 1.0 + dt_s * (g_conv + g_env) / self._c_envelope

        # 右端项（含显式强迫；Q_int_eff/制冷钳已在上面定义——自限增益项
        # 与 rhs 共用同一组热流，见 ② 逐栋自限钳注释）
        rhs_indoor = (
            self._T_indoor
            + dt_s
            * (Q_int_eff + solar + Q_supply + g_inf * T_amb - Q_cool)
            / self._c_air
        )
        rhs_envelope = (
            self._T_envelope
            + dt_s * (g_env * T_amb) / self._c_envelope
        )

        # 2×2 求逆（Cramer 法则，向量化）
        det = m11 * m22 - m12 * m21
        inv_det = 1.0 / det
        # M⁻¹ = inv_det · [[m22, −m12], [−m21, m11]]
        T_indoor_new = inv_det * (m22 * rhs_indoor - m12 * rhs_envelope)
        T_envelope_new = inv_det * (-m21 * rhs_indoor + m11 * rhs_envelope)

        if commit:
            self._T_indoor = T_indoor_new
            self._T_envelope = T_envelope_new
            # 蓄冷 SOC 推进（spec §5.1）：SOC += (charge·rte − discharge)·dt_h，
            # clamp 到 [0, capacity]。仅 commit 推进——GS 干跑（commit=False）
            # 不推进蓄冷状态，与 T_indoor 同语义。
            if cooling_charge_mw > 0.0 or cooling_discharge_mw > 0.0:
                d_soc = (charge_i * self._cs_rte - discharge_i) * dt_h
                self._cs_soc_arr = np.clip(
                    self._cs_soc_arr + d_soc, 0.0, self._cs_capacity
                )
                self.cold_storage_soc = self._cs_soc_arr.tolist()

        # 回水温度（逐楼：T_return = T_supply − Q_supply / m_dot_cp）
        # 流量加权聚合（仅统计有出流的楼）
        has_flow = Q_supply > 0.0
        if np.any(has_flow):
            T_return_i = np.where(
                has_flow,
                T_supply - Q_supply / self._m_dot_cp,
                self._T_indoor,
            )
            # 夹紧到 [T_indoor, T_supply]
            T_return_i = np.maximum(
                self._T_indoor, np.minimum(T_supply, T_return_i)
            )
            weights = np.where(has_flow, self._m_dot_cp, 0.0)
            T_return = float(np.sum(T_return_i * weights) / np.sum(weights))
        else:
            T_return = float(np.mean(self._T_indoor))

        # 总需热量 = 散热器供热量之和 [MW]
        Q_zone_mw = float(np.sum(Q_supply) / 1e6)

        # 制冷能力子集均值（方案 A 2026-08-13）：zone 观测 = 制冷子集均值
        # ——混合 zone（采暖住宅 + 制冷商业楼）不被未制冷住宅均值拖出舒适
        # 带。无冷却成员 → 整体均值（纯采暖 zone 观测语义逐位不变）。
        # 2026-08-15：**面积加权**——制冷子集含退化建筑（composer 数据
        # 异常：footprint 1 m²、c_air 1.2 kJ/K——wuhan zone 0 22% 栋数但
        # 仅 4.8% 面积，handoff P2 清洗项），算术均值被无热容建筑主导
        # （收到制冷即漂）→ 观测漂 4.6K → 闭环 C7 拉回超容量 fallback。
        # 面积加权 = 实际使用面积的平均温度（工程惯例），退化面积占比
        # 小不主导。
        n_cool = int(self._cooling_mask.sum())
        if n_cool > 0:
            _cool_mask = self._cooling_mask
            T_indoor_cooling_mean = float(
                np.average(
                    self._T_indoor[_cool_mask],
                    weights=self._floor_area[_cool_mask],
                )
            )
        else:
            T_indoor_cooling_mean = float(np.mean(self._T_indoor))

        # 采暖子集均值（2026-08-16 P1-1 供热窗口观测口径）：供热闭环的
        # zone 观测 = **采暖子集**（emitter_UA > 0 / is_heated）面积加权
        # 均值——与 LP zone 供热模型（building_archetypes 采暖集）同源同
        # 集。旧实现供热窗口沿用 T_indoor_cooling_mean：混合 zone 的观测
        # 混入**未采暖**制冷能力建筑（如虚拟城 industrial 27 W/m² 内热
        # 自由运行），自由漂移拖出舒适带 → LP 观测回喂不可行（P1-1 批次
        # 3 供热闭环过热/fallback 根因之二）。无采暖成员 → 整体均值。
        heated_mask = self._emitter_UA > 0.0
        if np.any(heated_mask):
            T_indoor_heated_mean = float(
                np.average(
                    self._T_indoor[heated_mask],
                    weights=self._floor_area[heated_mask],
                )
            )
        else:
            T_indoor_heated_mean = float(np.mean(self._T_indoor))

        return {
            "T_indoor": self._T_indoor.copy(),
            "T_indoor_cooling_mean": T_indoor_cooling_mean,
            "T_indoor_heated_mean": T_indoor_heated_mean,
            "T_return": T_return,
            "Q_zone_mw": Q_zone_mw,
        }
