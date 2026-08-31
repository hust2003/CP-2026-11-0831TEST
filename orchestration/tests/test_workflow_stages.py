"""orchestration.core.workflow_stages — 数据准备阶段 builder 测试。

覆盖 4 个新阶段（procedural_city → compose → legacy → forge）：

- YAML 工作流 ``full-pipeline.yml`` 加载 + 构建
- 4 个新阶段注册到 ``STAGE_REGISTRY``
- 各阶段 builder 独立运行（mock 外部依赖）
- 全链路 8 阶段 ``run_dag`` 集成测试

测试策略
--------
各 builder 在函数体内以 ``from x import y`` 延迟导入外部依赖，
因此 mock 必须打在 **定义处**（``composer.procedural_city.orchestrator.
generate_procedural_city`` 等），而非 ``workflow_stages`` 模块属性。

``ProceduralCityData`` / ``LegacyGenerated`` 构造依赖 geopandas /
``Demographics`` 等重型对象，测试中直接 mock 这两个类本身（替换为
轻量 fake），避免拉真实构造逻辑。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from orchestration.core.pipeline import (
    RunContext,
    Stage,
    StageContext,
    StageResult,
    run_dag,
)
from orchestration.core.workflow import (
    STAGE_REGISTRY,
    WorkflowDef,
    WorkflowStageSpec,
    build_stages,
    load_workflow,
    register_stage,
)
from orchestration.core.workflow_stages import (
    _procedural_data_store,
    build_compose_stage,
    build_forge_stage,
    build_legacy_stage,
    build_procedural_city_stage,
)

# ---------------------------------------------------------------------------
# 共享 helper
# ---------------------------------------------------------------------------


def _make_run(scenario_id: str, tmp_path: Path) -> RunContext:
    """构造测试用 RunContext（derived_dir 指向 tmp_path）。"""
    derived = tmp_path / scenario_id
    derived.mkdir(parents=True, exist_ok=True)
    return RunContext(
        scenario_id=scenario_id,
        scenario_path=derived / "scenario.json",
        derived_dir=derived,
    )


def _make_ctx(run: RunContext, name: str) -> StageContext:
    """构造测试用 StageContext（stage 字段仅用于日志，可传空 Stage）。"""
    return StageContext(run=run, stage=Stage(name=name, fn=lambda _c: StageResult(name)))


@pytest.fixture(autouse=True)
def _clear_procedural_store() -> None:
    """每个测试前后清空 _procedural_data_store，避免跨测试污染。"""
    _procedural_data_store.clear()
    yield
    _procedural_data_store.clear()


# ---------------------------------------------------------------------------
# 轻量 fake（避免构造真实的 ProceduralCityData / LegacyGenerated）
# ---------------------------------------------------------------------------


class FakeProceduralCityData:
    """代换 ``ProceduralCityData``：仅需 buildings_raw / roads 可 len()。"""

    def __init__(self, n_buildings: int = 4, n_roads: int = 2) -> None:
        self.buildings_raw = [{"id": i} for i in range(n_buildings)]
        self.roads = [{"id": i} for i in range(n_roads)]


class FakeLegacyOutput:
    """代换 ``LegacyGenerated``：写函数仅读取 .city / .coverage_check。"""

    def __init__(self, city: str) -> None:
        self.city = city
        self.coverage_check = 0.5
        self.pipes: list[Any] = []
        self.secondary_pipes: list[Any] = []
        self.substations: list[Any] = []
        self.existing_sources: dict[int, dict[str, float]] = {}
        self.remaining_capacity: list[float] = []
        self.calibration: Any = None


# ---------------------------------------------------------------------------
# 1. full-pipeline.yml 加载 + 构建
# ---------------------------------------------------------------------------


def test_full_pipeline_yaml_loads() -> None:
    """加载 full-pipeline.yml → 8 个阶段、依赖链正确。"""
    definition = load_workflow("orchestration/workflows/full-pipeline.yml")

    assert definition.name == "full-pipeline"
    assert len(definition.stages) == 8

    ids = [s.id for s in definition.stages]
    assert ids == [
        "procedural_city", "compose", "legacy", "forge",
        "investment", "operation", "materialize", "closed_loop",
    ]

    depends_map = {s.id: s.depends_on for s in definition.stages}
    assert depends_map["procedural_city"] == []
    assert depends_map["compose"] == ["procedural_city"]
    assert depends_map["legacy"] == ["compose"]
    assert depends_map["forge"] == ["legacy"]
    assert depends_map["investment"] == ["forge"]
    assert depends_map["operation"] == ["investment"]
    assert depends_map["materialize"] == ["operation"]
    assert depends_map["closed_loop"] == ["materialize"]

    # legacy 阶段应携带 legacy_yaml / defaults_yaml 参数
    legacy = next(s for s in definition.stages if s.id == "legacy")
    assert legacy.params["legacy_yaml"] == "data/config/legacy/legacy.yaml"
    assert legacy.params["defaults_yaml"] == "data/config/legacy/defaults.yaml"

    # closed_loop 应携带 n_steps / mode 参数
    cl = next(s for s in definition.stages if s.id == "closed_loop")
    assert cl.params == {"n_steps": 24, "mode": "lp"}

    # 全部 8 个阶段应能成功构建（注册 + 依赖校验）
    stages = build_stages(definition)
    assert [s.name for s in stages] == ids


def test_full_pipeline_custom_params_override(tmp_path: Path) -> None:
    """build_stages 应用 params 到 builder 闭包（legacy_yaml 覆盖）。

    通过 mock 前置依赖使 builder 执行到 ``LegacyParams.from_yaml``，
    验证 ``legacy_yaml`` 参数被正确转发。
    """
    import numpy as np

    definition = WorkflowDef(
        name="custom-legacy",
        stages=[
            WorkflowStageSpec(id="legacy", params={"legacy_yaml": "/custom/legacy.yaml"}),
        ],
    )
    stages = build_stages(definition)
    assert len(stages) == 1

    # 准备 meta.json（builder 在 from_yaml 之前会读它）
    city_dir = tmp_path / "cust"
    city_dir.mkdir(parents=True, exist_ok=True)
    (city_dir / "cust_meta.json").write_text(
        json.dumps({"weather": {"climate_zone": "2"},
                     "demographics": {"heating_area_10k_m2": 100.0}}),
        encoding="utf-8",
    )

    run = _make_run("cust", tmp_path)
    ctx = _make_ctx(run, "legacy")

    from composer.legacy_generator import LegacyParams

    from_yaml_calls: list[str] = []
    fake_params = LegacyParams()
    fake_out = FakeLegacyOutput("cust")

    def fake_from_yaml(path: str) -> LegacyParams:
        from_yaml_calls.append(path)
        return fake_params

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "composer.legacy_generator.LegacyParams.from_yaml",
            classmethod(lambda cls, path: fake_from_yaml(path)),
        )
        mp.setattr(
            "composer.legacy_generator.generate_legacy",
            lambda city, arr, meta, *, seed, params, calibration, heat_index: fake_out,
        )
        mp.setattr(
            "composer.legacy_generator.load_compose_arrays",
            lambda cd, cid: {
                "centroids": np.zeros((2, 2)),
                "floor_area": np.ones(2),
                "is_heated": np.ones(2),
                "zone_id": np.array([0, 1]),
            },
        )
        mp.setattr(
            "composer.legacy_generator.load_legacy_defaults",
            lambda path: {"heat_index": {"2": 55.0}},
        )
        mp.setattr("composer.legacy_generator.resolve_heat_index", lambda d, cz: 55.0)
        mp.setattr(
            "composer.legacy_generator.build_calibration",
            lambda city, **kw: None,
        )
        mp.setattr(
            "composer.legacy_generator.write_legacy_meta",
            lambda od, out: Path(od) / out.city / f"{out.city}_legacy_meta.json",
        )
        mp.setattr(
            "composer.legacy_generator.write_legacy_gpkg",
            lambda od, out: Path(od) / out.city / f"{out.city}_legacy_network.gpkg",
        )
        mp.setattr(
            "composer.legacy_generator.write_legacy_meta_summary",
            lambda bd, city: Path(bd) / city / "summary.json",
        )
        mp.setattr("orchestration.core.workflow_stages._COMPOSE_OUT_ROOT", tmp_path)

        stages[0].fn(ctx)

    assert from_yaml_calls == ["/custom/legacy.yaml"]


# ---------------------------------------------------------------------------
# 2. 注册表
# ---------------------------------------------------------------------------


def test_data_prep_stages_registered() -> None:
    """4 个新阶段 id 全部在 STAGE_REGISTRY 中。"""
    for stage_id in ("procedural_city", "compose", "legacy", "forge"):
        assert stage_id in STAGE_REGISTRY, (
            f"{stage_id!r} 未注册；已注册: {sorted(STAGE_REGISTRY)}"
        )


# ---------------------------------------------------------------------------
# 3. procedural_city 阶段
# ---------------------------------------------------------------------------


def test_procedural_city_stage_runs(tmp_path: Path) -> None:
    """mock generate_procedural_city → builder 调用它、缓存数据、返回 ok。"""
    run = _make_run("vcity01", tmp_path)
    ctx = _make_ctx(run, "procedural_city")

    fake_data = FakeProceduralCityData(n_buildings=7, n_roads=2)

    with pytest.MonkeyPatch.context() as mp:
        # 用 FakeProceduralCityData 代换真实类，使 isinstance 检查通过
        mp.setattr("composer.procedural_city.config.ProceduralCityData", FakeProceduralCityData)
        mp.setattr(
            "composer.procedural_city.orchestrator.generate_procedural_city",
            lambda config, seed, verbose: fake_data,
        )
        result = build_procedural_city_stage(ctx, preset="small")

    assert result.status == "ok"
    assert result.stage == "procedural_city"
    assert result.artifacts["city"] == "vcity01"
    assert result.artifacts["n_buildings"] == "7"
    assert result.artifacts["n_roads"] == "2"

    # 验证数据已缓存
    assert "vcity01" in _procedural_data_store
    assert _procedural_data_store["vcity01"] is fake_data


def test_procedural_city_stage_failure(tmp_path: Path) -> None:
    """generate_procedural_city 抛异常 → builder 返回 failed，不缓存。"""
    run = _make_run("vcity02", tmp_path)
    ctx = _make_ctx(run, "procedural_city")

    def boom(config, seed, verbose):
        raise RuntimeError("rng exploded")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("composer.procedural_city.config.ProceduralCityData", FakeProceduralCityData)
        mp.setattr(
            "composer.procedural_city.orchestrator.generate_procedural_city", boom
        )
        result = build_procedural_city_stage(ctx)

    assert result.status == "failed"
    assert "rng exploded" in result.message
    assert "vcity02" not in _procedural_data_store


# ---------------------------------------------------------------------------
# 4. compose 阶段
# ---------------------------------------------------------------------------


def test_compose_stage_runs(tmp_path: Path) -> None:
    """mock compose_city，预填 _procedural_data_store → builder 调用 compose_city。"""
    scenario_id = "vcity03"
    fake_data = FakeProceduralCityData(n_buildings=1, n_roads=0)
    _procedural_data_store[scenario_id] = fake_data

    run = _make_run(scenario_id, tmp_path)
    ctx = _make_ctx(run, "compose")

    calls: dict[str, Any] = {}

    def fake_compose(city, *, seed, force, out_dir, virtual):
        calls["city"] = city
        calls["seed"] = seed
        calls["force"] = force
        calls["out_dir"] = out_dir
        calls["virtual"] = virtual
        # 写出使 builder 通过存在性检查的占位文件
        city_dir = Path(out_dir) / city
        city_dir.mkdir(parents=True, exist_ok=True)
        (city_dir / f"{city}.gpkg").write_text("gpkg")
        (city_dir / f"{city}.npz").write_text("npz")
        (city_dir / f"{city}_meta.json").write_text("{}")
        return []  # warnings

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("composer.pipeline.compose_city", fake_compose)
        result = build_compose_stage(ctx, seed=123, force=True, out_dir=str(tmp_path))

    assert result.status == "ok"
    assert result.stage == "compose"
    assert result.artifacts["city"] == scenario_id
    # compose_city 以 virtual=data 调用
    assert calls["virtual"] is fake_data
    assert calls["seed"] == 123
    assert calls["force"] is True


def test_compose_stage_missing_data(tmp_path: Path) -> None:
    """_procedural_data_store 无数据 → builder 返回 failed。"""
    run = _make_run("vcity04", tmp_path)
    ctx = _make_ctx(run, "compose")

    result = build_compose_stage(ctx)

    assert result.status == "failed"
    assert "no ProceduralCityData" in result.message


# ---------------------------------------------------------------------------
# 5. legacy 阶段
# ---------------------------------------------------------------------------


def test_legacy_stage_runs(tmp_path: Path) -> None:
    """mock generate_legacy + 写函数 → builder 读 params 并调用 generate_legacy。

    重点验证 ``legacy_yaml`` 参数路径被转发到 ``LegacyParams.from_yaml``。
    """
    import numpy as np

    scenario_id = "vcity05"
    custom_yaml = str(tmp_path / "legacy.yaml")

    # 构造最小 meta.json（builder 会读 weather.climate_zone + demographics）
    city_dir = tmp_path / scenario_id
    city_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "weather": {"climate_zone": "2"},
        "demographics": {"heating_area_10k_m2": 500.0},
    }
    (city_dir / f"{scenario_id}_meta.json").write_text(
        json.dumps(meta), encoding="utf-8"
    )

    run = _make_run(scenario_id, tmp_path)
    ctx = _make_ctx(run, "legacy")

    arrays = {
        "centroids": np.zeros((3, 2)),
        "floor_area": np.ones(3),
        "is_heated": np.ones(3),
        "zone_id": np.array([0, 1, 2]),
    }

    from composer.legacy_generator import LegacyParams

    legacy_calls: dict[str, Any] = {}
    from_yaml_calls: list[str] = []

    fake_params = LegacyParams()
    fake_out = FakeLegacyOutput(scenario_id)

    def fake_from_yaml(path: str) -> LegacyParams:
        from_yaml_calls.append(path)
        return fake_params

    def fake_generate(city, arr, meta, *, seed, params, calibration, heat_index):
        legacy_calls["city"] = city
        legacy_calls["seed"] = seed
        legacy_calls["params"] = params
        legacy_calls["heat_index"] = heat_index
        return fake_out

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "composer.legacy_generator.LegacyParams.from_yaml",
            classmethod(lambda cls, path: fake_from_yaml(path)),
        )
        mp.setattr("composer.legacy_generator.generate_legacy", fake_generate)
        mp.setattr(
            "composer.legacy_generator.load_compose_arrays",
            lambda cd, cid: arrays,
        )
        mp.setattr(
            "composer.legacy_generator.load_legacy_defaults",
            lambda path: {"heat_index": {"2": 55.0}},
        )
        mp.setattr("composer.legacy_generator.resolve_heat_index", lambda d, cz: 55.0)
        mp.setattr("composer.legacy_generator.build_calibration", lambda city, **kw: None)
        mp.setattr(
            "composer.legacy_generator.write_legacy_meta",
            lambda od, out: Path(od) / out.city / f"{out.city}_legacy_meta.json",
        )
        mp.setattr(
            "composer.legacy_generator.write_legacy_gpkg",
            lambda od, out: Path(od) / out.city / f"{out.city}_legacy_network.gpkg",
        )
        mp.setattr(
            "composer.legacy_generator.write_legacy_meta_summary",
            lambda bd, city: Path(bd) / city / "summary.json",
        )
        mp.setattr("orchestration.core.workflow_stages._COMPOSE_OUT_ROOT", tmp_path)

        result = build_legacy_stage(
            ctx, seed=7, legacy_yaml=custom_yaml,
            defaults_yaml=str(tmp_path / "defaults.yaml"),
        )

    assert result.status == "ok"
    assert result.stage == "legacy"
    assert result.artifacts["city"] == scenario_id
    # 关键断言：legacy_yaml 参数路径被转发到 LegacyParams.from_yaml
    assert from_yaml_calls == [custom_yaml]
    assert legacy_calls["seed"] == 7
    assert legacy_calls["params"] is fake_params


# ---------------------------------------------------------------------------
# 6. forge 阶段
# ---------------------------------------------------------------------------


def test_forge_stage_runs(tmp_path: Path) -> None:
    """mock build_scenario_from_composer → builder 写 scenario.json。"""
    scenario_id = "vcity06"

    run = _make_run(scenario_id, tmp_path)
    ctx = _make_ctx(run, "forge")

    # 伪造 ScenarioModel：只需 model_dump_json() 返回合法 JSON
    class FakeScenario:
        def model_dump_json(self, by_alias: bool = False) -> str:
            return json.dumps({"meta": {"id": scenario_id}, "zones": []})

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "thermanexus.forge.scenario_builder.build_scenario_from_composer",
            lambda city, builder, defaults_yaml, city_dir: FakeScenario(),
        )
        # scenario_path() 依赖 THERMANEXUS_CONFIG_DIR → 指向 tmp_path
        mp.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))

        result = build_forge_stage(ctx, builder="single")

    assert result.status == "ok"
    assert result.stage == "forge"
    assert result.artifacts["scenario_id"] == scenario_id

    # 验证 scenario.json 已写入 derived_dir
    out_path = tmp_path / scenario_id / "scenario.json"
    assert out_path.exists()
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written["meta"]["id"] == scenario_id


def test_forge_stage_failure(tmp_path: Path) -> None:
    """build_scenario_from_composer 抛异常 → builder 返回 failed。"""
    run = _make_run("vcity07", tmp_path)
    ctx = _make_ctx(run, "forge")

    def boom(city, builder, defaults_yaml, city_dir):
        raise RuntimeError("forge broken")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "thermanexus.forge.scenario_builder.build_scenario_from_composer", boom
        )
        result = build_forge_stage(ctx)

    assert result.status == "failed"
    assert "forge broken" in result.message


# ---------------------------------------------------------------------------
# 7. 全链路集成：8 阶段 run_dag
# ---------------------------------------------------------------------------


def test_full_pipeline_integration(tmp_path: Path) -> None:
    """mock 4 个数据准备函数 → 全链路 8 阶段 run_dag 按序执行。"""
    scenario_id = "integ01"
    run = _make_run(scenario_id, tmp_path)

    # 注册 4 个数据准备阶段（若已被自动注册则覆盖，保证可调用）
    def make_data_prep_stage(name: str, fn):
        register_stage(name, fn)

    # ── procedural_city builder ──
    fake_data = FakeProceduralCityData(n_buildings=4, n_roads=1)

    def proc_builder(ctx: StageContext, **params: Any) -> StageResult:
        _procedural_data_store[ctx.run.scenario_id] = fake_data
        return StageResult(
            stage="procedural_city",
            status="ok",
            artifacts={"city": ctx.run.scenario_id, "n_buildings": "4"},
        )

    # ── compose builder ──
    def compose_builder(ctx: StageContext, **params: Any) -> StageResult:
        data = _procedural_data_store.get(ctx.run.scenario_id)
        if data is None:
            return StageResult(stage="compose", status="failed", message="no data")
        out_dir = Path(params.get("out_dir", tmp_path))
        city_dir = out_dir / ctx.run.scenario_id
        city_dir.mkdir(parents=True, exist_ok=True)
        (city_dir / f"{ctx.run.scenario_id}.gpkg").write_text("g")
        (city_dir / f"{ctx.run.scenario_id}.npz").write_text("n")
        (city_dir / f"{ctx.run.scenario_id}_meta.json").write_text(
            json.dumps({"weather": {"climate_zone": "2"},
                        "demographics": {"heating_area_10k_m2": 100.0}})
        )
        return StageResult(
            stage="compose",
            status="ok",
            artifacts={"city": ctx.run.scenario_id, "city_dir": str(city_dir)},
        )

    # ── legacy builder ──
    def legacy_builder(ctx: StageContext, **params: Any) -> StageResult:
        return StageResult(
            stage="legacy",
            status="ok",
            artifacts={"city": ctx.run.scenario_id, "legacy_meta": "/x_meta.json"},
        )

    # ── forge builder ──
    def forge_builder(ctx: StageContext, **params: Any) -> StageResult:
        out = tmp_path / ctx.run.scenario_id / "scenario.json"
        out.write_text(json.dumps({"meta": {"id": ctx.run.scenario_id}}))
        return StageResult(
            stage="forge",
            status="ok",
            artifacts={"scenario_id": ctx.run.scenario_id, "scenario_path": str(out)},
        )

    make_data_prep_stage("procedural_city", proc_builder)
    make_data_prep_stage("compose", compose_builder)
    make_data_prep_stage("legacy", legacy_builder)
    make_data_prep_stage("forge", forge_builder)

    # 构建 8 阶段 DAG
    definition = WorkflowDef(
        name="integration",
        stages=[
            WorkflowStageSpec(id="procedural_city"),
            WorkflowStageSpec(id="compose", depends_on=["procedural_city"]),
            WorkflowStageSpec(id="legacy", depends_on=["compose"]),
            WorkflowStageSpec(id="forge", depends_on=["legacy"]),
            WorkflowStageSpec(id="investment", depends_on=["forge"]),
            WorkflowStageSpec(id="operation", depends_on=["investment"]),
            WorkflowStageSpec(id="materialize", depends_on=["operation"]),
            WorkflowStageSpec(id="closed_loop", depends_on=["materialize"],
                          params={"n_steps": 6, "mode": "lp"}),
        ],
    )
    stages = build_stages(definition)
    assert len(stages) == 8

    # mock 4 个优化阶段（避免真实 LP 求解）
    def fake_investment(sid, sp):
        return StageResult("investment", "ok", artifacts={"investment": "/inv.json"})

    def fake_operation(sid):
        return StageResult("operation", "ok", artifacts={"operation": "/op.json"})

    def fake_materialize(sid, dd):
        return StageResult("materialize", "ok", artifacts={"derived": str(dd)})

    def fake_closed_loop(sid, n_steps, mode):
        return StageResult("closed_loop", "ok", artifacts={"cl": "/cl.json"})

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("orchestration.core.workflow.stage_investment", fake_investment)
        mp.setattr("orchestration.core.workflow.stage_operation", fake_operation)
        mp.setattr("orchestration.core.workflow.stage_materialize", fake_materialize)
        mp.setattr("orchestration.core.workflow.stage_closed_loop", fake_closed_loop)
        # 持久化指向 tmp_path
        mp.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))

        pipe_run = run_dag(stages, run)

    assert pipe_run.status == "done", f"pipeline failed: {pipe_run.error}"
    assert pipe_run.scenario_id == scenario_id

    # 8 个阶段全部 ok
    for name in [
        "procedural_city", "compose", "legacy", "forge",
        "investment", "operation", "materialize", "closed_loop",
    ]:
        assert pipe_run.stages[name].status == "ok", (
            f"阶段 {name} 状态 {pipe_run.stages[name].status}: "
            f"{pipe_run.stages[name].message}"
        )

    # 验证数据流：procedural_city → compose 传递了数据
    assert _procedural_data_store[scenario_id] is fake_data
    # forge 阶段写入了 scenario.json
    assert (tmp_path / scenario_id / "scenario.json").exists()
