"""S9 技术组合枚举器 + 双目标排名——规则钉死测试（spec v2 §3.1/§3.2）。"""

from thermanexus.analysis.mix_enumeration import (
    BASE_LOAD_SOURCES,
    DEFAULT_EPSILON_POINTS,
    PURE_ELECTRIC_SOURCES,
    SOURCE_UNIVERSE,
    enumerate_mixes,
    nondominated_points,
    rank_mixes,
)


def test_source_universe_pinned():
    """源全集 6 种钉死（spec v2 §3.1）。"""
    assert set(SOURCE_UNIVERSE) == {
        "coal_chp", "gas_boiler", "air_source_hp",
        "solar_thermal", "biomass_boiler", "electric_boiler",
    }
    assert len(SOURCE_UNIVERSE) == 6
    assert {"coal_chp", "gas_boiler", "biomass_boiler"} == BASE_LOAD_SOURCES
    assert {"electric_boiler", "air_source_hp"} == PURE_ELECTRIC_SOURCES


def test_mix_filter_rules():
    """规则 ①-④（spec v2 P1-3 钉死）：每个枚举组合全部满足。"""
    mixes = enumerate_mixes()
    for m in mixes:
        assert any(s in BASE_LOAD_SOURCES for s in m)  # ① 含 ≥1 基荷源
        assert any(s not in BASE_LOAD_SOURCES for s in m)  # ② 含 ≥1 清洁源
        assert 2 <= len(m) <= 4  # ③ 组合源数 ∈ [2, 4]
        assert not set(m) <= PURE_ELECTRIC_SOURCES  # ④ 排除纯电组合
        assert all(s in SOURCE_UNIVERSE for s in m)


def test_enumerate_mixes_deterministic_count():
    """计数收敛可测：按钉死规则实际计数 = 42（记录于 spec v2 计数说明）。

    推导（基荷 3 × 清洁 3，50 全组合在 ①+② 过滤后）：
      |m|=2: 3×3 = 9；|m|=3: C(3,1)C(3,2)+C(3,2)C(3,1) = 18；
      |m|=4: C(3,1)C(3,3)+C(3,2)C(3,2)+C(3,3)C(3,1) = 15；Σ = 42。
    注意：spec 估算 "~20-30" 偏低——报告与实现均以实际计数 42 为准。
    """
    mixes = enumerate_mixes()
    assert len(mixes) == 42
    # 确定性：两次调用结果一致，且组合内源按固定顺序排序
    assert mixes == enumerate_mixes()
    assert all(tuple(sorted(m)) == m for m in mixes)
    assert len({tuple(sorted(m)) for m in mixes}) == 42  # 无重复


def test_enumerate_mixes_covers_all_sources():
    """每个源至少出现在一个组合中——全集覆盖无遗漏。"""
    mixes = enumerate_mixes()
    seen = {s for m in mixes for s in m}
    assert seen == set(SOURCE_UNIVERSE)


def test_epsilon_grid_default_7():
    """ε 网格默认 7 点参数化（覆盖 pareto.py 默认 20 点，S9 v2 P2）。"""
    assert DEFAULT_EPSILON_POINTS == 7


def test_rank_mixes_nondominated_front():
    """排名表：双目标（成本 + 排放）非支配排序。

    三组合示例——mix0（低成本高排放）与 mix1（高成本低排放）构成
    成本-排放权衡前沿；mix2 在成本与排放上同时劣于二者（被支配）。
    """
    rows = [
        {
            "mix_id": "0",
            "sources": ["coal_chp", "gas_boiler"],
            "points": [
                {"cost_cny": 1.0e8, "emission_tco2": 5.0e4},
                {"cost_cny": 1.2e8, "emission_tco2": 4.0e4},
            ],
        },
        {
            "mix_id": "1",
            "sources": ["gas_boiler", "air_source_hp"],
            "points": [
                {"cost_cny": 1.1e8, "emission_tco2": 3.0e4},
                {"cost_cny": 1.4e8, "emission_tco2": 2.0e4},
            ],
        },
        {
            "mix_id": "2",
            "sources": ["biomass_boiler", "solar_thermal"],
            "points": [
                {"cost_cny": 1.3e8, "emission_tco2": 6.0e4},
                {"cost_cny": 1.5e8, "emission_tco2": 4.5e4},
            ],
        },
    ]
    ranked = rank_mixes(rows)
    ranked_ids = [r["mix_id"] for r in ranked]
    assert ranked_ids == ["0", "1", "2"]  # 成本升序
    assert ranked[0]["on_front"] is True  # mix0：低成本（前沿）
    assert ranked[1]["on_front"] is True  # mix1：低排放（前沿，权衡）
    assert ranked[2]["on_front"] is False  # mix2：被 mix0 与 mix1 双支配
    # 排名表携带源组合与管径成本构成单列字段
    assert ranked[0]["sources"] == ["coal_chp", "gas_boiler"]
    assert "pipe_capex_cny" in ranked[0] and "pump_cost_cny" in ranked[0]


def test_nondominated_points_global_front():
    """最优解集：全部 ε 网格点点级非支配（跨组合合并，标注来源组合）。

    沿用 test_rank_mixes_nondominated_front 的数据——点级合并后：
      (1.0e8, 5.0e4) 来自 mix0；(1.1e8, 3.0e4)、(1.4e8, 2.0e4) 来自 mix1；
      mix2 的全部点被支配。mix0 的排放最优点 (1.2e8, 4.0e4) 被
      mix1 的 (1.1e8, 3.0e4) 支配——组合级排名与点级最优解集的差异示例。
    """
    rows = [
        {
            "mix_id": "0",
            "sources": ["coal_chp", "gas_boiler"],
            "points": [
                {"cost_cny": 1.0e8, "emission_tco2": 5.0e4},
                {"cost_cny": 1.2e8, "emission_tco2": 4.0e4},
            ],
        },
        {
            "mix_id": "1",
            "sources": ["gas_boiler", "air_source_hp"],
            "points": [
                {"cost_cny": 1.1e8, "emission_tco2": 3.0e4},
                {"cost_cny": 1.4e8, "emission_tco2": 2.0e4},
            ],
        },
        {
            "mix_id": "2",
            "sources": ["biomass_boiler", "solar_thermal"],
            "points": [
                {"cost_cny": 1.3e8, "emission_tco2": 6.0e4},
                {"cost_cny": 1.5e8, "emission_tco2": 4.5e4},
            ],
        },
    ]
    front = nondominated_points(rows)
    assert [(p["cost_cny"], p["emission_tco2"], p["mix_id"]) for p in front] == [
        (1.0e8, 5.0e4, "0"),
        (1.1e8, 3.0e4, "1"),
        (1.4e8, 2.0e4, "1"),
    ]
    # 不可行点（cost/emission 缺失）被排除
    rows[0]["points"].append({"cost_cny": None, "emission_tco2": None})
    assert len(nondominated_points(rows)) == 3


def test_rank_mixes_cross_fields_semantics():
    """交叉字段名实相符（review 修复）：``emission_min`` 是排放最优代表点
    的排放（全组合最低），``cost_at_emission_opt`` 是该代表点的成本——
    两者同点；与成本最优点排放 ``emission_tco2`` 区分，旧字段名移除。

    成本最优点 (1.0e8, 5.0e4) 与排放最优点 (1.4e8, 1.0e4) 分离——若
    字段名与内容不符（存成成本最优点排放），断言直接失败。
    """
    rows = [
        {
            "mix_id": "m",
            "sources": ["coal_chp", "gas_boiler"],
            "points": [
                {"cost_cny": 1.0e8, "emission_tco2": 5.0e4,
                 "pipe_capex_cny": 1.0e6, "pump_cost_cny": 2.0e5},
                {"cost_cny": 1.4e8, "emission_tco2": 1.0e4,
                 "pipe_capex_cny": 2.0e6, "pump_cost_cny": 3.0e5},
            ],
        },
    ]
    r = rank_mixes(rows)[0]
    assert r["cost_cny"] == 1.0e8            # 成本最优点成本
    assert r["emission_tco2"] == 5.0e4       # 成本最优点排放
    assert r["emission_min"] == 1.0e4        # 排放最优点排放 = 全组合最低
    assert r["cost_at_emission_opt"] == 1.4e8  # 与 emission_min 同点
    assert r["emission_min"] != r["emission_tco2"]  # 两代表点分离——字段区分可测
    assert "emission_at_cost_opt" not in r   # 旧字段名已移除


def test_nondominated_points_dedup_objective_duplicates():
    """去重：同 (cost_cny, emission_tco2) 目标值的点（ε 帽不紧同解 /
    跨组合同目标值）只保留首次出现，``mix_ids`` 记录全部贡献组合——
    "来自 N 个组合"统计的数据来源。"""
    rows = [
        {
            "mix_id": "a",
            "sources": ["coal_chp", "gas_boiler"],
            "points": [
                {"cost_cny": 1.0e8, "emission_tco2": 5.0e4},
                {"cost_cny": 1.0e8, "emission_tco2": 5.0e4},  # 同组合同解
                {"cost_cny": 1.05e8, "emission_tco2": 4.5e4},  # 非支配独立点
            ],
        },
        {
            "mix_id": "b",
            "sources": ["gas_boiler", "air_source_hp"],
            "points": [
                {"cost_cny": 1.0e8, "emission_tco2": 5.0e4},  # 跨组合重复
                {"cost_cny": 1.1e8, "emission_tco2": 3.0e4},
            ],
        },
    ]
    front = nondominated_points(rows)
    pairs = [(p["cost_cny"], p["emission_tco2"]) for p in front]
    assert len(pairs) == len(set(pairs)) == 3  # 输出唯一
    assert pairs[0] == (1.0e8, 5.0e4)           # 成本升序：去重组最先
    first = front[0]
    assert first["mix_id"] == "a"               # 首现组合标注保留
    assert first["mix_ids"] == ["a", "a", "b"]  # 全部贡献组合记录
    # "来自 N 个组合"统计：全部点的 mix_ids 并集
    assert {m for p in front for m in p["mix_ids"]} == {"a", "b"}


def test_nondominated_points_dedup_tolerance():
    """去重容差：LP 数值噪声量级内的目标值尾差合并为同一点（默认
    rel_tol=1e-9 / abs_tol=1 CNY·tCO₂），真实分离的目标值不受影响。"""
    # 噪声尾差（成本差 1e-4 CNY、排放差 1e-7 tCO₂——求解器浮点噪声量级）
    rows_noise = [
        {
            "mix_id": "a",
            "sources": ["coal_chp", "gas_boiler"],
            "points": [
                {"cost_cny": 1.0e8, "emission_tco2": 5.0e4},
                {"cost_cny": 1.0e8 + 1e-4, "emission_tco2": 5.0e4 - 1e-7},
            ],
        },
    ]
    front = nondominated_points(rows_noise)
    assert len(front) == 1                      # 噪声尾差合并
    assert front[0]["mix_ids"] == ["a", "a"]
    # 真实分离（成本差 2e7 CNY）——非支配且不被合并
    rows_real = [
        {
            "mix_id": "a",
            "sources": ["coal_chp", "gas_boiler"],
            "points": [
                {"cost_cny": 1.0e8, "emission_tco2": 5.0e4},
                {"cost_cny": 1.2e8, "emission_tco2": 4.0e4},
            ],
        },
    ]
    front = nondominated_points(rows_real)
    assert len(front) == 2
    assert [p["mix_id"] for p in front] == ["a", "a"]
