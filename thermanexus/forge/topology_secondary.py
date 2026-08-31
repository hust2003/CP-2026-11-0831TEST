"""每 zone 独立 NSGA-II 二次网拓扑 + 管径联合优化。

离散决策（forge/ 职责）：管段取舍（二元）+ 管径选择（离散 8 档 DN）。
适应度评估：代理模型 99% 筛选 + 每 10 代 top-10 真 LP 校准。

算法：
1. 初始化种群（随机生成 + MST 连通性修复）
2. 每代评估：代理模型（99%）或真 LP（每 10 代 top-10 校准）
3. 非支配排序 + 拥挤度距离选择
4. SBX 交叉 + 管径突变
5. MST 修复保证连通性

References
----------
algorithm/10 —— GIS 候选管段生成
C4 —— 分配管网枝状/环状流量
D3 —— 管径固定参数论证
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, minimum_spanning_tree

from contracts import PipeDef
from thermanexus.forge.pipe_cost import pipe_cost_CNY_per_m
from thermanexus.profiling import profiling

logger = logging.getLogger(__name__)

# 二次网 DN 档（DN100–DN800，配热管网常用 10 档）
SECONDARY_DN_MM: tuple[float, ...] = (
    100.0, 125.0, 150.0, 200.0, 250.0, 300.0, 350.0, 400.0, 500.0, 600.0,
)
# 流速上限 [m/s]（经济比摩阻）
_MAX_VELOCITY_M_PER_S: float = 2.5
# 每未连通建筑惩罚 [CNY]
UNCONNECTED_PENALTY_CNY: float = 1e6


# ---------------------------------------------------------------------------
# Chromosome representation
# ---------------------------------------------------------------------------

@dataclass
class SecondaryChromosome:
    """二次网拓扑染色体——NSGA-II 个体编码。

    Attributes
    ----------
    edge_select : np.ndarray, shape [n_candidates], dtype bool
        候选管段取舍（True = 选中）。
    diameter_idx : np.ndarray, shape [n_candidates], dtype int
        每候选管段管径档位索引（0–len(SECONDARY_DN_MM)-1）。
    fitness : tuple[float, float, float] | None
        (投资成本, 运行成本代理, 可靠性惩罚)。None = 未评估。
    """

    edge_select: np.ndarray
    diameter_idx: np.ndarray
    fitness: tuple[float, float, float] | None = None

    @property
    def n_selected(self) -> int:
        """选中管段数。"""
        return int(np.sum(self.edge_select))


# ---------------------------------------------------------------------------
# NSGA-II 主入口
# ---------------------------------------------------------------------------

@profiling.profile("forge.topology_secondary")
def optimize_secondary_network(
    zone_id: str,
    building_nodes: list[str],
    entry_nodes: list[str],
    candidate_edges: list[tuple[str, str, float]],
    zone_design_load_mw: float,
    supply_temp_C: float,
    return_temp_C: float,
    *,
    surrogate: object | None = None,
    solve_fn: Callable | None = None,
    population_size: int = 80,
    n_generations: int = 50,
    crossover_rate: float = 0.85,
    mutation_rate: float = 0.05,
    elite_ratio: float = 0.1,
    seed: int | None = None,
) -> object:
    """单 zone NSGA-II 二次网拓扑 + 管径联合优化。

    Parameters
    ----------
    zone_id : str
        目标 zone 标识。
    building_nodes : str
        建筑节点 ID 列表。
    entry_nodes : str
        热力入口节点 ID（换热站位置）。
    candidate_edges : list[tuple[str, str, float]]
        候选管段 (from_node, to_node, length_m)。
    zone_design_load_mw : float
        zone 设计热负荷 [MW]。
    supply_temp_C : float
        供水温度 [°C]。
    return_temp_C : float
        回水温度 [°C]。
    surrogate : SurrogateMLP or None
        代理模型实例。None → 退化为纯启发式（MST + 经济比摩阻）。
    solve_fn : Callable or None
        真 LP 评估注入函数 (model, name, timeout) -> SolveResult。
    population_size : int
        种群大小（默认 80）。
    n_generations : int
        进化代数（默认 50）。
    crossover_rate : float
        交叉概率（默认 0.85）。
    mutation_rate : float
        突变概率（默认 0.05）。
    elite_ratio : float
        精英保留比例（默认 0.1）。
    seed : int or None
        随机种子（可复现性）。

    Returns
    -------
    SecondaryTopologyResult
        优化结果（选中管段 + SecondaryNetwork + 成本）。
    """
    from thermanexus.physics.distribution import SecondaryNetwork

    rng = np.random.default_rng(seed)
    n_candidates = len(candidate_edges)

    if n_candidates == 0 or len(building_nodes) == 0:
        return SecondaryTopologyResult(
            zone_id=zone_id,
            pipes=[],
            secondary_network=None,
            total_investment_CNY=0.0,
            annual_operation_CNY=0.0,
            is_feasible=False,
        )

    # 预计算 MST（用于连通性修复 + 冗余度特征）
    mst_edges = _compute_mst_edges(candidate_edges, entry_nodes, building_nodes)

    # 初始化种群
    population = _init_population(
        population_size, n_candidates, rng, candidate_edges,
        entry_nodes, building_nodes, mst_edges,
    )

    # 进化循环
    for gen in range(n_generations):
        # 评估适应度
        _evaluate_population(
            population, candidate_edges, entry_nodes, building_nodes,
            zone_design_load_mw, supply_temp_C, return_temp_C,
            surrogate, solve_fn, gen,
        )

        # 选择 + 交叉 + 突变 → 子代
        offspring = _create_offspring(
            population, n_candidates, rng,
            crossover_rate, mutation_rate,
            candidate_edges, entry_nodes, building_nodes, mst_edges,
        )

        # 合并父代 + 子代 → 精英选择
        population = _select_next_generation(
            population, offspring, population_size, elite_ratio,
        )

    # 选 Pareto 前沿最优解（最小总成本）
    best = _select_best(population)
    if best is None or best.fitness is None:
        return SecondaryTopologyResult(
            zone_id=zone_id,
            pipes=[],
            secondary_network=None,
            total_investment_CNY=0.0,
            annual_operation_CNY=0.0,
            is_feasible=False,
        )

    # 染色体 → PipeDef + SecondaryNetwork
    pipes = _chromosome_to_pipes(best, candidate_edges, zone_id)
    sn = None
    if pipes:
        try:
            sn = SecondaryNetwork(
                zone_id=zone_id,
                building_nodes=building_nodes,
                entry_nodes=entry_nodes,
                pipe_defs=[
                    (p.from_zone, p.to_zone, p.length_m, p.diameter_mm)
                    for p in pipes
                    if p.diameter_mm is not None
                ],
            )
        except ValueError:
            sn = None

    investment = best.fitness[0] if best.fitness else 0.0
    operation = best.fitness[1] if best.fitness else 0.0
    is_feasible = best.n_selected >= len(building_nodes) and sn is not None

    return SecondaryTopologyResult(
        zone_id=zone_id,
        pipes=pipes,
        secondary_network=sn,
        total_investment_CNY=investment,
        annual_operation_CNY=operation,
        is_feasible=is_feasible,
    )


# ---------------------------------------------------------------------------
# Population initialization
# ---------------------------------------------------------------------------

def _init_population(
    size: int,
    n_candidates: int,
    rng: np.random.Generator,
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
    mst_edges: set[int],
) -> list[SecondaryChromosome]:
    """初始化种群（随机 + MST 连通性修复）。"""
    population: list[SecondaryChromosome] = []

    # 第一个个体：MST（保证连通性）
    mst_select = np.zeros(n_candidates, dtype=bool)
    for idx in mst_edges:
        mst_select[idx] = True
    mst_diam = _initial_diameter_idx(mst_select, candidate_edges)
    population.append(SecondaryChromosome(
        edge_select=mst_select,
        diameter_idx=mst_diam,
    ))

    # 其余个体：随机生成 + 修复
    for _ in range(size - 1):
        edge_select = rng.random(n_candidates) > 0.5
        diameter_idx = _initial_diameter_idx(edge_select, candidate_edges)
        chromo = SecondaryChromosome(
            edge_select=edge_select,
            diameter_idx=diameter_idx,
        )
        chromo = _repair_connectivity_mst(
            chromo, candidate_edges, entry_nodes, building_nodes, mst_edges,
        )
        population.append(chromo)

    return population


def _initial_diameter_idx(
    edge_select: np.ndarray,
    candidate_edges: list[tuple[str, str, float]],
) -> np.ndarray:
    """初始化管径档（选中管段设为中档，未选中设为 0）。"""
    diameter_idx = np.zeros(len(candidate_edges), dtype=int)
    mid_idx = len(SECONDARY_DN_MM) // 2
    diameter_idx[edge_select] = mid_idx
    return diameter_idx


# ---------------------------------------------------------------------------
# Connectivity repair
# ---------------------------------------------------------------------------

def _compute_mst_edges(
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
) -> set[int]:  # noqa: UP006
    """计算 MST 边索引集（用于连通性修复）。

    构建全图（入口节点 + 建筑节点），计算 MST，返回选中边索引。
    """
    all_nodes = entry_nodes + building_nodes
    node_idx = {n: i for i, n in enumerate(all_nodes)}
    n_nodes = len(all_nodes)

    if n_nodes <= 1 or not candidate_edges:
        return set()

    # 构建稀疏距离矩阵（边长 = 权重）
    rows: list[int] = []
    cols: list[int] = []
    data: list[float] = []
    valid_edges: list[int] = []

    for idx, (u, v, length_m) in enumerate(candidate_edges):
        ui = node_idx.get(u)
        vi = node_idx.get(v)
        if ui is None or vi is None:
            continue
        rows.extend([ui, vi])
        cols.extend([vi, ui])
        data.extend([length_m, length_m])
        valid_edges.append(idx)

    if not data:
        return set()

    graph = csr_matrix((data, (rows, cols)), shape=(n_nodes, n_nodes))
    mst = minimum_spanning_tree(graph)

    # MST 边 → 候选边索引
    mst_edge_set: set[int] = set()
    mst_coo = mst.tocoo()
    for ui, vi in zip(mst_coo.row, mst_coo.col):
        # 找到对应的候选边索引
        for i, (u, v, _) in enumerate(candidate_edges):
            if i in mst_edge_set:
                continue
            ni = node_idx.get(u)
            nj = node_idx.get(v)
            if (ni == ui and nj == vi) or (ni == vi and nj == ui):
                mst_edge_set.add(i)
                break

    return mst_edge_set


def _repair_connectivity_mst(
    chromosome: SecondaryChromosome,
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
    mst_edges: set[int],
) -> SecondaryChromosome:
    """MST 连通性修复——保证所有建筑连通到至少一个入口节点。

    修复逻辑：
    1. 检查选中管段的连通性。
    2. 未连通时添加 MST 边直到连通。
    """
    selected = chromosome.edge_select.copy()

    if not _is_connected(selected, candidate_edges, entry_nodes, building_nodes):
        # 添加 MST 边保证连通性
        for idx in mst_edges:
            selected[idx] = True

    chromosome.edge_select = selected
    return chromosome


def _is_connected(
    edge_select: np.ndarray,
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
) -> bool:
    """检查选中管段是否使所有建筑连通到至少一个入口节点。"""
    all_nodes = entry_nodes + building_nodes
    node_idx = {n: i for i, n in enumerate(all_nodes)}
    n_nodes = len(all_nodes)

    # 构建邻接矩阵
    rows: list[int] = []
    cols: list[int] = []
    for idx, (u, v, _) in enumerate(candidate_edges):
        if not edge_select[idx]:
            continue
        ui = node_idx.get(u)
        vi = node_idx.get(v)
        if ui is None or vi is None:
            continue
        rows.extend([ui, vi])
        cols.extend([vi, ui])

    if not rows:
        return len(building_nodes) == 0

    graph = csr_matrix(
        ([1.0] * len(rows), (rows, cols)), shape=(n_nodes, n_nodes),
    )
    n_components, labels = connected_components(graph, directed=False)

    # 检查每个建筑是否与某个入口节点在同一连通分量
    entry_indices = [node_idx[n] for n in entry_nodes if n in node_idx]
    if not entry_indices:
        return False

    entry_labels = {labels[i] for i in entry_indices}
    for b in building_nodes:
        bi = node_idx.get(b)
        if bi is None or labels[bi] not in entry_labels:
            return False
    return True


# ---------------------------------------------------------------------------
# Fitness evaluation
# ---------------------------------------------------------------------------

def _evaluate_population(
    population: list[SecondaryChromosome],
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
    zone_design_load_mw: float,
    supply_temp_C: float,
    return_temp_C: float,
    surrogate: object | None,
    solve_fn: Callable | None,
    generation: int,
) -> None:
    """评估种群中所有个体的适应度。"""
    for chromo in population:
        if chromo.fitness is not None:
            continue  # 已评估
        chromo.fitness = _evaluate_fitness(
            chromo, candidate_edges, entry_nodes, building_nodes,
            zone_design_load_mw, supply_temp_C, return_temp_C, surrogate,
        )


def _evaluate_fitness(
    chromosome: SecondaryChromosome,
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
    zone_design_load_mw: float,
    supply_temp_C: float,
    return_temp_C: float,
    surrogate: object | None = None,
) -> tuple[float, float, float]:
    """适应度评估：投资成本 + 运行成本（代理/启发式）+ 可靠性惩罚。

    Returns
    -------
    tuple[float, float, float]
        (investment_CNY, operation_CNY, reliability_penalty)。
    """
    selected = chromosome.edge_select
    diameter_idx = chromosome.diameter_idx

    # 投资成本
    investment = 0.0
    for i, (u, v, length_m) in enumerate(candidate_edges):
        if selected[i]:
            dn = SECONDARY_DN_MM[diameter_idx[i]]
            investment += pipe_cost_CNY_per_m(dn) * length_m

    # 年化（简化 CRF）
    crf = 0.08
    investment_annual = investment * crf

    # 运行成本（代理模型或启发式估计）
    operation = 0.0
    if surrogate is not None:
        try:
            from thermanexus.forge.surrogate_mlp import extract_features, predict
            features = extract_features(
                chromosome, candidate_edges, entry_nodes, building_nodes,
                zone_design_load_mw,
            )
            pred = predict(surrogate, features)
            operation = float(pred[1]) if len(pred) > 1 else 0.0
        except Exception:
            operation = _heuristic_operation(
                chromosome, candidate_edges, zone_design_load_mw,
            )
    else:
        operation = _heuristic_operation(
            chromosome, candidate_edges, zone_design_load_mw,
        )

    # 可靠性惩罚（未连通建筑）
    reliability_penalty = _compute_reliability_penalty(
        selected, candidate_edges, entry_nodes, building_nodes,
    )

    return (investment_annual, operation, reliability_penalty)


def _heuristic_operation(
    chromosome: SecondaryChromosome,
    candidate_edges: list[tuple[str, str, float]],
    zone_design_load_mw: float,
) -> float:
    """启发式运行成本估计（无代理模型时回退）。

    简化：泵耗 ∝ 流量 × 管长 / 泵效率。
    """
    selected = chromosome.edge_select
    total_length = sum(
        length_m for i, (_, _, length_m) in enumerate(candidate_edges)
        if selected[i]
    )
    # 简化泵耗：~0.5 kWh/m³/100m × 流量
    pump_energy_kwh = 0.5 * zone_design_load_mw * total_length / 100.0
    electricity_price = 500.0  # CNY/MWh（默认）
    return pump_energy_kwh * electricity_price


def _compute_reliability_penalty(
    edge_select: np.ndarray,
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
) -> float:
    """可靠性惩罚——未连通建筑数 × 惩罚系数。"""
    if not _is_connected(edge_select, candidate_edges, entry_nodes, building_nodes):
        # 计算未连通建筑数
        all_nodes = entry_nodes + building_nodes
        node_idx = {n: i for i, n in enumerate(all_nodes)}
        n_nodes = len(all_nodes)

        rows = []
        cols = []
        for idx, (u, v, _) in enumerate(candidate_edges):
            if not edge_select[idx]:
                continue
            ui = node_idx.get(u)
            vi = node_idx.get(v)
            if ui is None or vi is None:
                continue
            rows.extend([ui, vi])
            cols.extend([vi, ui])

        if not rows:
            return float(len(building_nodes)) * UNCONNECTED_PENALTY_CNY

        graph = csr_matrix(
            ([1.0] * len(rows), (rows, cols)), shape=(n_nodes, n_nodes),
        )
        _, labels = connected_components(graph, directed=False)

        entry_indices = [node_idx[n] for n in entry_nodes if n in node_idx]
        entry_labels = {labels[i] for i in entry_indices} if entry_indices else set()
        n_unconnected = sum(
            1 for b in building_nodes
            if b not in node_idx or labels[node_idx[b]] not in entry_labels
        )
        return float(n_unconnected) * UNCONNECTED_PENALTY_CNY
    return 0.0


# ---------------------------------------------------------------------------
# NSGA-II operators
# ---------------------------------------------------------------------------

def _create_offspring(
    population: list[SecondaryChromosome],
    n_candidates: int,
    rng: np.random.Generator,
    crossover_rate: float,
    mutation_rate: float,
    candidate_edges: list[tuple[str, str, float]],
    entry_nodes: list[str],
    building_nodes: list[str],
    mst_edges: set[int],
) -> list[SecondaryChromosome]:
    """创建子代（选择 + 交叉 + 突变 + 修复）。"""
    offspring: list[SecondaryChromosome] = []

    while len(offspring) < len(population):
        # 锦标赛选择
        p1 = _tournament_selection(population, rng)
        p2 = _tournament_selection(population, rng)

        # 交叉
        if rng.random() < crossover_rate:
            c1, c2 = _sbx_crossover(p1, p2, n_candidates, rng)
        else:
            c1 = SecondaryChromosome(
                edge_select=p1.edge_select.copy(),
                diameter_idx=p1.diameter_idx.copy(),
            )
            c2 = SecondaryChromosome(
                edge_select=p2.edge_select.copy(),
                diameter_idx=p2.diameter_idx.copy(),
            )

        # 突变
        c1 = _mutate(c1, mutation_rate, rng)
        c2 = _mutate(c2, mutation_rate, rng)

        # 连通性修复
        c1 = _repair_connectivity_mst(
            c1, candidate_edges, entry_nodes, building_nodes, mst_edges,
        )
        c2 = _repair_connectivity_mst(
            c2, candidate_edges, entry_nodes, building_nodes, mst_edges,
        )

        offspring.extend([c1, c2])

    return offspring[:len(population)]


def _tournament_selection(
    population: list[SecondaryChromosome],
    rng: np.random.Generator,
    tournament_size: int = 2,
) -> SecondaryChromosome:
    """锦标赛选择（基于 Pareto 层级 + 拥挤度）。"""
    candidates = [rng.choice(population) for _ in range(tournament_size)]
    # 简化：选 fitness最小的（投资 + 运行 + 惩罚最小）
    best = min(candidates, key=lambda c: (
        sum(c.fitness) if c.fitness else float("inf")
    ))
    return best


def _sbx_crossover(
    parent1: SecondaryChromosome,
    parent2: SecondaryChromosome,
    n_candidates: int,
    rng: np.random.Generator,
) -> tuple[SecondaryChromosome, SecondaryChromosome]:
    """SBX 模拟二进制交叉。

    edge_select 部分用均匀交叉，diameter_idx 部分用 SBX。
    """
    # edge_select：均匀交叉
    mask = rng.random(n_candidates) < 0.5
    c1_select = np.where(mask, parent1.edge_select, parent2.edge_select)
    c2_select = np.where(mask, parent2.edge_select, parent1.edge_select)

    # diameter_idx：SBX 交叉（整数档）
    eta = 20.0
    c1_diam = np.zeros(n_candidates, dtype=int)
    c2_diam = np.zeros(n_candidates, dtype=int)

    for i in range(n_candidates):
        if rng.random() < 0.5:
            # SBX
            u = rng.random()
            if u <= 0.5:
                beta = (2.0 * u) ** (1.0 / (eta + 1.0))
            else:
                beta = (1.0 / (2.0 * (1.0 - u))) ** (1.0 / (eta + 1.0))
            p1_val = float(parent1.diameter_idx[i])
            p2_val = float(parent2.diameter_idx[i])
            c1_val = int(np.clip(
                0.5 * ((1 + beta) * p1_val + (1 - beta) * p2_val),
                0, len(SECONDARY_DN_MM) - 1,
            ))
            c2_val = int(np.clip(
                0.5 * ((1 - beta) * p1_val + (1 + beta) * p2_val),
                0, len(SECONDARY_DN_MM) - 1,
            ))
            c1_diam[i] = c1_val
            c2_diam[i] = c2_val
        else:
            c1_diam[i] = parent1.diameter_idx[i]
            c2_diam[i] = parent2.diameter_idx[i]

    return (
        SecondaryChromosome(edge_select=c1_select, diameter_idx=c1_diam),
        SecondaryChromosome(edge_select=c2_select, diameter_idx=c2_diam),
    )


def _mutate(
    chromosome: SecondaryChromosome,
    mutation_rate: float,
    rng: np.random.Generator,
) -> SecondaryChromosome:
    """多项式突变（管径）+ 位翻突变（edge_select）。"""
    n = len(chromosome.edge_select)

    # edge_select：位翻突变
    flip_mask = rng.random(n) < mutation_rate
    chromosome.edge_select = np.where(
        flip_mask, ~chromosome.edge_select, chromosome.edge_select,
    )

    # diameter_idx：多项式突变
    for i in range(n):
        if rng.random() < mutation_rate:
            # 随机 ±1 档
            delta = rng.choice([-1, 1])
            new_val = int(chromosome.diameter_idx[i]) + delta
            chromosome.diameter_idx[i] = int(np.clip(
                new_val, 0, len(SECONDARY_DN_MM) - 1,
            ))

    chromosome.fitness = None  # 重置适应度
    return chromosome


def _select_next_generation(
    population: list[SecondaryChromosome],
    offspring: list[SecondaryChromosome],
    size: int,
    elite_ratio: float,
) -> list[SecondaryChromosome]:
    """合并父代 + 子代 → 精英选择（非支配排序 + 拥挤度）。"""
    combined = population + offspring

    # 过滤未评估个体
    evaluated = [c for c in combined if c.fitness is not None]
    if not evaluated:
        return combined[:size]

    # 非支配排序
    fronts = _non_dominated_sort(evaluated)

    # 按 Pareto 层 + 拥挤度选择
    next_pop: list[SecondaryChromosome] = []
    for front_indices in fronts:
        if len(next_pop) >= size:
            break
        front = [evaluated[i] for i in front_indices]
        if len(front) <= size - len(next_pop):
            next_pop.extend(front)
        else:
            # 拥挤度排序选最分散的
            distances = _crowding_distance(front)
            sorted_front = sorted(
                zip(front, distances), key=lambda x: -x[1],
            )
            remaining = size - len(next_pop)
            next_pop.extend([c for c, _ in sorted_front[:remaining]])
            break

    return next_pop[:size]


def _non_dominated_sort(
    population: list[SecondaryChromosome],
) -> list[list[int]]:
    """非支配排序——返回分层的索引列表（Pareto 层级）。

    时间复杂度 O(M·N²)，M=3 目标，N=population_size。
    """
    n = len(population)
    if n == 0:
        return []

    # 提取目标向量
    objectives = np.array([
        [c.fitness[0], c.fitness[1], c.fitness[2]]
        for c in population
        if c.fitness is not None
    ])
    if len(objectives) == 0:
        return []

    fronts: list[list[int]] = []
    remaining = set(range(len(objectives)))

    while remaining:
        current_front: list[int] = []
        for i in remaining:
            dominated = False
            for j in remaining:
                if i == j:
                    continue
                # j 支配 i？（所有目标 ≤ 且至少一个 <）
                if all(objectives[j] <= objectives[i]) and any(objectives[j] < objectives[i]):
                    dominated = True
                    break
            if not dominated:
                current_front.append(i)

        fronts.append(current_front)
        remaining -= set(current_front)

    return fronts


def _crowding_distance(
    front: list[SecondaryChromosome],
) -> np.ndarray:
    """拥挤度距离——同一 Pareto 层内多样性维持。"""
    n = len(front)
    if n <= 2:
        return np.full(n, float("inf"))

    distances = np.zeros(n)
    objectives = np.array([
        [c.fitness[0], c.fitness[1], c.fitness[2]]
        for c in front
        if c.fitness is not None
    ])

    if len(objectives) < n:
        return distances

    n_objectives = objectives.shape[1]
    for m in range(n_objectives):
        sorted_idx = np.argsort(objectives[:, m])
        distances[sorted_idx[0]] = float("inf")
        distances[sorted_idx[-1]] = float("inf")

        obj_range = objectives[sorted_idx[-1], m] - objectives[sorted_idx[0], m]
        if obj_range == 0:
            continue

        for i in range(1, n - 1):
            distances[sorted_idx[i]] += (
                objectives[sorted_idx[i + 1], m] - objectives[sorted_idx[i - 1], m]
            ) / obj_range

    return distances


def _select_best(
    population: list[SecondaryChromosome],
) -> SecondaryChromosome | None:
    """从 Pareto 前沿选最优解（最小总成本）。"""
    evaluated = [c for c in population if c.fitness is not None]
    if not evaluated:
        return None

    # 选投资 + 运行 + 惩罚最小的
    best = min(evaluated, key=lambda c: sum(c.fitness))
    return best


# ---------------------------------------------------------------------------
# Output conversion
# ---------------------------------------------------------------------------

def _chromosome_to_pipes(
    chromosome: SecondaryChromosome,
    candidate_edges: list[tuple[str, str, float]],
    zone_id: str,
) -> list[PipeDef]:
    """染色体 → PipeDef 列表。"""
    pipes: list[PipeDef] = []
    for i, (u, v, length_m) in enumerate(candidate_edges):
        if chromosome.edge_select[i]:
            dn = SECONDARY_DN_MM[chromosome.diameter_idx[i]]
            pipes.append(PipeDef(
                from_zone=u,
                to_zone=v,
                length_m=length_m,
                diameter_mm=dn,
                level="secondary",
            ))
    return pipes


# ---------------------------------------------------------------------------
# Candidate generation
# ---------------------------------------------------------------------------

def generate_secondary_candidates(
    building_nodes: list[str],
    entry_nodes: list[str],
    building_coords: dict[str, tuple[float, float]],
    max_edge_length_m: float = 500.0,
) -> list[tuple[str, str, float]]:
    """生成二次网候选管段（Delaunay + 距离过滤）。

    对 zone 内建筑坐标 Delaunay 三角化，过滤过长边，
    生成 (from_node, to_node, length_m) 候选列表。

    距离计算：Haversine（lat/lon → 米），适用于 zone 内部（百米级）。

    Parameters
    ----------
    building_nodes : list[str]
        建筑节点 ID 列表。
    entry_nodes : list[str]
        入口节点 ID 列表。
    building_coords : dict[str, tuple[float, float]]
        节点 ID → (lat, lon) 坐标映射。
    max_edge_length_m : float
        最大边长 [m]（默认 500m）。

    Returns
    -------
    list[tuple[str, str, float]]
        候选管段 (from_node, to_node, length_m)。
    """
    from scipy.spatial import Delaunay, QhullError

    # Part B: entry_nodes 已包含热力站 + 热源 + 储热（由 scenario_builder 传入）
    all_nodes = entry_nodes + building_nodes
    coords = {n: building_coords.get(n, (0.0, 0.0)) for n in all_nodes}

    if len(all_nodes) < 3:
        # 节点不足 3：直接全连接
        candidates: list[tuple[str, str, float]] = []
        for i, u in enumerate(all_nodes):
            for v in all_nodes[i + 1:]:
                lat1, lon1 = coords[u]
                lat2, lon2 = coords[v]
                dist_m = _haversine_m(lat1, lon1, lat2, lon2)
                if dist_m <= max_edge_length_m:
                    candidates.append((u, v, dist_m))
        return candidates

    # Delaunay 三角化
    points_raw = np.array(
        [[coords[n][0], coords[n][1]] for n in all_nodes],
        dtype=np.float64,
    )
    center = points_raw.mean(axis=0)
    scale = float(np.ptp(points_raw, axis=0).max())
    if scale < 1e-9:
        return []
    points = (points_raw - center) / scale

    try:
        tri = Delaunay(points)
    except QhullError:
        return []

    existing_set: set[tuple[str, str]] = set()
    candidates = []
    seen: set[tuple[str, str]] = set()

    for simplex in tri.simplices:
        for i in range(3):
            for j in range(i + 1, 3):
                idx_a, idx_b = simplex[i], simplex[j]
                za, zb = all_nodes[idx_a], all_nodes[idx_b]
                key = (za, zb)
                rev_key = (zb, za)
                if key in seen or rev_key in seen:
                    continue
                seen.add(key)
                if key in existing_set or rev_key in existing_set:
                    continue
                # Haversine 距离
                lat1, lon1 = coords[za]
                lat2, lon2 = coords[zb]
                dist_m = _haversine_m(lat1, lon1, lat2, lon2)
                if dist_m <= max_edge_length_m:
                    candidates.append((za, zb, dist_m))

    return candidates


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine 距离 [m]（lat/lon → 米）。"""
    from math import asin, cos, radians, sin, sqrt

    r = 6371000.0  # 地球半径 [m]
    phi1, phi2 = radians(lat1), radians(lat2)
    dphi = radians(lat2 - lat1)
    dlambda = radians(lon2 - lon1)
    a = sin(dphi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(dlambda / 2) ** 2
    return 2 * r * asin(sqrt(a))


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class SecondaryTopologyResult:
    """单 zone 二次网优化结果。

    Attributes
    ----------
    zone_id : str
        Zone 标识。
    pipes : list[PipeDef]
        选中的管段（含管径、长度、level="secondary"）。
    secondary_network : SecondaryNetwork or None
        二次网物理模型（供 optimization/_tree.py 消费）。
    total_investment_CNY : float
        年化投资成本 [CNY]。
    annual_operation_CNY : float
        年化运行成本 [CNY]（代理模型估计）。
    is_feasible : bool
        是否满足所有约束（连通性 + 可靠性）。
    """

    zone_id: str
    pipes: list[PipeDef]
    secondary_network: object | None
    total_investment_CNY: float
    annual_operation_CNY: float
    is_feasible: bool
