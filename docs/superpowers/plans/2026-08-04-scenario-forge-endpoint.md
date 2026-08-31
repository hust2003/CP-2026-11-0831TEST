# Scenario Forge Endpoint + First-Gen Removal 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增 `POST /scenario/forge` 草稿生成端点，并完全移除第一代手工场景（default-001 / small-city-clean-001 / southern-new-build-001）。

**Architecture:** forge 端点从 composer 产出生成可编辑 ScenarioModel 草稿（不落盘），用户经现有 `POST /scenario` 保存。第一代场景删除后，前端/测试默认场景统一替换为 xian-001。

**Tech Stack:** FastAPI + Pydantic（camelCase alias）、PyYAML registry、pytest、TypeScript。

**Spec:** `docs/superpowers/specs/2026-08-04-scenario-forge-endpoint-design.md`

---

### Task 1: POST /scenario/forge 端点

**Files:**
- Create: `tests/test_api/test_forge.py`
- Modify: `thermanexus/api/schemas.py`（文件末尾追加两个 model）
- Create: `thermanexus/api/routes/forge.py`
- Modify: `thermanexus/api/main.py`（import + include_router）
- Modify: `thermanexus/api/CLAUDE.md`（端点表 + 契约段落）

- [ ] **Step 1: Write the failing test**

创建 `tests/test_api/test_forge.py`（沿用 `tests/test_scenario_builder.py` 的 `_HAS_XIAN_COMPOSED` skip 模式；西安 composer 产出在 gitignored `data/composed/`，缺失时跳过而非失败）：

```python
"""Tests for POST /scenario/forge — forge 草稿生成端点。

真实路径（single + 西安）用 composer 实际产出；builder 选择与错误路径
用 mock，避免跑完整 MultiZoneBuilder。

data/composed/ 是 gitignored 产物——西安未 compose 时跳过（与
tests/test_scenario_builder.py 同一模式）。
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from contracts import ScenarioModel
from thermanexus.api.main import app

CLIENT = TestClient(app)

_HAS_XIAN_COMPOSED = (
    Path(__file__).resolve().parent.parent.parent
    / "data" / "composed" / "city" / "西安" / "西安.npz"
).exists()

_XIAN_SCENARIO_PATH = Path("data/derived/xian-001/scenario.json")


@pytest.mark.skipif(not _HAS_XIAN_COMPOSED, reason="西安 not composed")
class TestForgeScenario:
    """POST /scenario/forge tests."""

    def test_forge_unknown_city_returns_404(self) -> None:
        resp = CLIENT.post("/scenario/forge", json={"city": "不存在的城市"})
        assert resp.status_code == 404
        assert "compose" in resp.json()["detail"]

    def test_forge_xian_single_returns_draft(self) -> None:
        resp = CLIENT.post("/scenario/forge", json={"city": "西安"})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["scenarioId"] == "xian-001"
        scenario = ScenarioModel.model_validate(data["scenario"])
        assert scenario.meta.id == "xian-001"
        assert len(scenario.spatial.zones) > 0

    def test_forge_default_builder_is_single(self) -> None:
        from thermanexus.forge.scenario_builder import SingleZoneBuilder

        with (
            patch("composer.pipeline.is_city_composed", return_value=True),
            patch(
                "thermanexus.forge.scenario_builder.build_scenario_from_composer",
                side_effect=_draft_factory,
            ) as mock_build,
        ):
            resp = CLIENT.post("/scenario/forge", json={"city": "西安"})
        assert resp.status_code == 200, resp.text
        mock_build.assert_called_once()
        assert mock_build.call_args.kwargs["builder"] is SingleZoneBuilder

    def test_forge_multi_uses_multi_zone_builder(self) -> None:
        from thermanexus.forge.scenario_builder import MultiZoneBuilder

        with (
            patch("composer.pipeline.is_city_composed", return_value=True),
            patch(
                "thermanexus.forge.scenario_builder.build_scenario_from_composer",
                side_effect=_draft_factory,
            ) as mock_build,
        ):
            resp = CLIENT.post("/scenario/forge", json={"city": "西安", "builder": "multi"})
        assert resp.status_code == 200, resp.text
        mock_build.assert_called_once()
        assert mock_build.call_args.kwargs["builder"] is MultiZoneBuilder

    def test_forge_invalid_builder_returns_422(self) -> None:
        resp = CLIENT.post("/scenario/forge", json={"city": "西安", "builder": "steam"})
        assert resp.status_code == 422


def _draft_factory(city: str, builder: type) -> ScenarioModel:
    """Return a valid ScenarioModel draft from the real xian-001 scenario file.

    Avoids constructing a full ScenarioModel inline (many required nested
    sections).  The saved xian-001 scenario is the canonical draft shape.
    """
    data = json.loads(_XIAN_SCENARIO_PATH.read_text(encoding="utf-8"))
    return ScenarioModel.model_validate(data)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_api/test_forge.py -v`
Expected: 4 tests fail（`POST /scenario/forge` 返回 404 Not Found——端点不存在），1 个 404 用例"碰巧"通过属正常

- [ ] **Step 3: Add schemas**

在 `thermanexus/api/schemas.py` 末尾追加（`Literal` 已在上方 `from typing import Any, Literal` 导入）：

```python
# --- POST /scenario/forge ---


class ForgeRequest(BaseModel):
    """Request body for POST /scenario/forge.

    Synced with ``frontend/types/scenario.ts``（前端未用时可不同步）.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    city: str = Field(description="City name matching composer output directory")
    builder: Literal["single", "multi"] = Field(
        default="single", description="Scenario builder: single-zone or multi-zone"
    )


class ForgeResponse(BaseModel):
    """Editable scenario draft generated from composer output.

    Not persisted — the caller saves via ``POST /scenario``.  The nested
    ``scenario`` keeps ScenarioModel's native snake_case (identical to the
    on-disk scenario.json shape, so the draft is directly POST-able).
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str = Field(description="Suggested scenario id (meta.id)")
    scenario: ScenarioModel = Field(description="Editable scenario draft")
```

在文件顶部追加 imports（`ScenarioModel` 从 contracts 顶层导入——api/ → contracts/ 依赖合法）：

```python
from contracts import ScenarioModel
```

- [ ] **Step 4: Create the route**

创建 `thermanexus/api/routes/forge.py`：

```python
"""POST /scenario/forge — forge 草稿生成端点。

从 composer 产出（``data/composed/city/{city}/``）生成可编辑场景草稿，
返回给调用方；**不落盘、不注册**——正式 scenario.json 由用户经
``POST /scenario`` 保存动作产出（见 spec 2026-08-04）。

composer 与 forge 均 lazy import：geopandas / osmnx 等重依赖只在
端点被调用时加载，不拖慢 API 启动。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from contracts import ScenarioModel
from thermanexus.api.schemas import ForgeRequest, ForgeResponse

router = APIRouter(prefix="/scenario/forge", tags=["forge"])


@router.post("", response_model=ForgeResponse)
async def forge_scenario(req: ForgeRequest) -> ForgeResponse:
    """Generate an editable scenario draft for a composed city.

    Returns a ``ScenarioModel`` draft (snake_case, identical shape to the
    on-disk scenario.json) plus the suggested ``meta.id``.  The caller may
    edit and persist it via ``POST /scenario``.

    Raises
    ------
    HTTPException
        404 if the city has not been composed; 422 if ``builder`` invalid
        (handled by FastAPI's Literal validation); 500 on forge failure.
    """
    from composer.pipeline import is_city_composed
    from thermanexus.forge.scenario_builder import (
        MultiZoneBuilder,
        SingleZoneBuilder,
        build_scenario_from_composer,
    )

    if not is_city_composed(req.city):
        raise HTTPException(
            status_code=404,
            detail=(
                f"City '{req.city}' has no composer output. "
                "Call POST /scenario/compose first."
            ),
        )

    builder = SingleZoneBuilder if req.builder == "single" else MultiZoneBuilder
    scenario: ScenarioModel = build_scenario_from_composer(
        req.city, builder=builder
    )
    return ForgeResponse(scenario_id=scenario.meta.id, scenario=scenario)
```

- [ ] **Step 5: Register the router in main.py**

在 `thermanexus/api/main.py` 的 import 块（`compose_router` 行附近）追加：

```python
from thermanexus.api.routes.forge import router as forge_router  # noqa: E402
```

在 `app.include_router(compose_router)` 之后追加：

```python
app.include_router(forge_router)
```

- [ ] **Step 6: Run test to verify it passes**

Run: `uv run pytest tests/test_api/test_forge.py -v`
Expected: 5 passed（西安未 compose 时跳过）

- [ ] **Step 7: Update api/CLAUDE.md**

端点表（`POST | /scenario/compose/{job_id}` 行之后）追加：

```
| `POST` | `/scenario/forge` | `ForgeRequest` `{"city": str, "builder": "single"\|"multi"}` | `ForgeResponse` `{"scenarioId", "scenario"}` | `api/routes/forge.py` |
```

端点契约段落（`POST /scenario/compose` 之后）追加：

```
### POST /scenario/forge

Request:  {"city": "西安", "builder": "single" | "multi"}
Response: {
    "scenario_id": "xian-001",   // forge 已生成的 meta.id
    "scenario": ScenarioModel    // 可编辑草稿（snake_case，与落盘 shape 一致）
}

从 composer 产出生成场景草稿，**不落盘不注册**；用户编辑后经 `POST /scenario` 保存。
`city` 未 compose → 404；`builder` 无效 → 422。
```

- [ ] **Step 8: Commit**

```bash
git add tests/test_api/test_forge.py thermanexus/api/schemas.py thermanexus/api/routes/forge.py thermanexus/api/main.py thermanexus/api/CLAUDE.md
git commit -m "feat(api): POST /scenario/forge — forge 草稿生成端点

composer 产出 → 可编辑 ScenarioModel 草稿（不落盘），用户经 POST /scenario 保存。
- ForgeRequest {city, builder?} / ForgeResponse {scenarioId, scenario}
- builder 可配置 single/multi，默认 single
- 未 compose 城市 404，无效 builder 422
- lazy import composer/forge，不影响 API 启动
"
```

---

### Task 2: POST /scenario registry 去重

**Files:**
- Modify: `tests/test_api_scenario.py`（TestCreateScenario 类内追加用例）
- Modify: `thermanexus/api/routes/scenario.py:136-148`（create_scenario 的 registry 写入）

- [ ] **Step 1: Write the failing test**

在 `tests/test_api_scenario.py` 的 `TestCreateScenario` 类内（`test_create_yaml_success` 之后）追加：

```python
    def test_create_duplicate_id_updates_registry_not_duplicates(self, client):
        resp1 = client.post("/scenario", json=SAMPLE_SCENARIO)
        assert resp1.status_code == 200
        resp2 = client.post("/scenario", json=SAMPLE_SCENARIO)
        assert resp2.status_code == 200
        listing = client.get("/scenario").json()
        assert len(listing) == 1
        assert listing[0]["id"] == "test-001"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_api_scenario.py::TestCreateScenario::test_create_duplicate_id_updates_registry_not_duplicates -v`
Expected: FAIL——registry 追加两条，`len(listing) == 2`

- [ ] **Step 3: Fix create_scenario**

`thermanexus/api/routes/scenario.py`，将 create_scenario 中的 registry 写入段（当前为 `registry.append(ScenarioMetaResponse(...))` 的整段）替换为：

```python
    # Sync to registry manifest — same id updates the entry, never duplicates
    entry = ScenarioMetaResponse(
        id=scenario.meta.id,
        name=scenario.meta.name,
        description=scenario.meta.description,
        base_preset=scenario.meta.base_preset,
        created=scenario.meta.created,
        tags=scenario.meta.tags,
    )
    registry = _load_registry()
    for i, item in enumerate(registry):
        if item.id == entry.id:
            registry[i] = entry
            break
    else:
        registry.append(entry)
    _write_registry(registry)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_api_scenario.py -v`
Expected: 全部通过（含新增去重用例）；现有 CRUD 用例不受影响

- [ ] **Step 5: Commit**

```bash
git add tests/test_api_scenario.py thermanexus/api/routes/scenario.py
git commit -m "fix(api): POST /scenario registry dedup — same id updates, no duplicates

forge 草稿重复保存同城场景会撞 id，追加会导致 registry 重复条目。
同 id 现在更新条目而非追加（文件覆盖行为不变）。
"
```

---

### Task 3: 删除第一代场景 + 重指测试

**Files:**
- Delete: `data/derived/default-001/`、`data/derived/small-city-clean-001/`、`data/derived/southern-new-build-001/`（gitignored，仅磁盘删除）
- Modify: `data/config/scenarios.yaml`（移除 3 个条目）
- Modify: `tests/test_integration/test_reuse_e2e.py:17,53`
- Modify: `tests/test_api_operation.py:19`
- Modify: `tests/test_thermasim/test_api_simulate.py:117`

- [ ] **Step 1: Delete first-gen scenario directories**

Run: `rm -rf data/derived/default-001 data/derived/small-city-clean-001 data/derived/southern-new-build-001`
Verify: `ls data/derived/` 不再包含这三个目录

- [ ] **Step 2: Remove registry entries**

编辑 `data/config/scenarios.yaml`，删除 `default-001`、`small-city-clean-001`、`southern-new-build-001` 三个 block（含各自 `- id:` 到下一个 `- id:` 前的全部行）。保留 `xian-001`、`chengdu-001`、`wuhan-001`。删除后文件结构：

```yaml
scenarios:
- id: xian-001
  name: 西安
  description: 西安市基准场景（寒冷地区）
  base_preset: ''
  created: '2026-07-22'
  tags:
  - 寒冷
- id: chengdu-001
  name: 成都
  description: 成都市南方新建场景（夏热冬冷，20 区，含江水源热泵）
  base_preset: ''
  created: '2026-08-04'
  tags:
  - 夏热冬冷
  - southern
  - new-build
  - heat-pump
- id: wuhan-001
  name: 武汉
  description: 武汉市南方新建场景（夏热冬冷，13 区，含江水源热泵）
  base_preset: ''
  created: '2026-08-04'
  tags:
  - 夏热冬冷
  - southern
  - new-build
  - heat-pump
```

Verify: `uv run python -c "import yaml; d=yaml.safe_load(open('data/config/scenarios.yaml')); print([s['id'] for s in d['scenarios']])"` → `['xian-001', 'chengdu-001', 'wuhan-001']`

- [ ] **Step 3: Re-point test_reuse_e2e**

`tests/test_integration/test_reuse_e2e.py`：

- L17：`_SCENARIO = Path("data/derived/default-001/scenario.json")` → `_SCENARIO = Path("data/derived/xian-001/scenario.json")`
- L53：`scenario_id="default-001", scenario_path=_SCENARIO` → `scenario_id="xian-001", scenario_path=_SCENARIO`
- L6 文档字符串：`default-001 全场景 LP` → `xian-001 全场景 LP`

- [ ] **Step 4: Re-point test_api_operation**

`tests/test_api_operation.py` L19：`SCENARIO_ID = "small-city-clean-001"` → `SCENARIO_ID = "xian-001"`
（该值只用于 mock 的 `_pipeline_result`，无真实场景加载，替换后不受影响）

- [ ] **Step 5: Re-point test_api_simulate**

`tests/test_thermasim/test_api_simulate.py` L117：`"scenario_id": "default-001",` → `"scenario_id": "xian-001",`

- [ ] **Step 6: Run affected tests**

Run:
```bash
uv run pytest tests/test_api_operation.py tests/test_integration/test_reuse_e2e.py tests/test_api_scenario.py -v
uv run pytest tests/test_thermasim/test_api_simulate.py -v
```
Expected: 全部通过（reuse_e2e 若需全场景 LP 求解，耗时 ~40s 属正常）

- [ ] **Step 7: Commit**

```bash
git add data/config/scenarios.yaml tests/test_integration/test_reuse_e2e.py tests/test_api_operation.py tests/test_thermasim/test_api_simulate.py
git commit -m "chore: remove first-gen scenarios, re-point tests to xian-001

第一代手工场景（default-001 / small-city-clean-001 / southern-new-build-001）
完全移除——compose → forge → 用户保存 是唯一正式产出路径（spec 2026-08-04）。
"
```

---

### Task 4: 前端默认场景替换

**Files:**
- Modify: `frontend/components/nav/LLMDrawer.tsx:30`
- Modify: `frontend/app/dev/page.tsx:77`
- Modify: `frontend/app/dashboard/page.tsx:158`
- Modify: `frontend/app/mpc/page.tsx:199`
- Modify: `frontend/package.json`（版本 bump）

- [ ] **Step 1: LLMDrawer 功能性默认场景**

`frontend/components/nav/LLMDrawer.tsx` L30：

```diff
-              <LLMChat scenarioId="default-001" />
+              <LLMChat scenarioId="xian-001" />
```

- [ ] **Step 2: dev 页面探针 id**

`frontend/app/dev/page.tsx` L77：

```diff
-      const res = await fetch(ep.path.replace("{id}", "default-001"), init);
+      const res = await fetch(ep.path.replace("{id}", "xian-001"), init);
```

- [ ] **Step 3: dashboard placeholder**

`frontend/app/dashboard/page.tsx` L158：

```diff
-              placeholder="场景 ID，如 default-001"
+              placeholder="场景 ID，如 xian-001"
```

- [ ] **Step 4: mpc placeholder**

`frontend/app/mpc/page.tsx` L199：

```diff
-                placeholder="default-001"
+                placeholder="xian-001"
```

- [ ] **Step 5: Bump frontend version + typecheck**

`frontend/package.json` L3：`"version": "0.1.11"` → `"version": "0.1.12"`

Run: `cd frontend && npx tsc --noEmit`
Expected: 无错误输出，exit 0

- [ ] **Step 6: Verify no first-gen references remain in frontend**

Run: `grep -rn "default-001\|small-city-clean-001\|southern-new-build-001" frontend/ --include="*.ts" --include="*.tsx" | grep -v node_modules`
Expected: 无输出

- [ ] **Step 7: Commit**

```bash
git add frontend/components/nav/LLMDrawer.tsx frontend/app/dev/page.tsx frontend/app/dashboard/page.tsx frontend/app/mpc/page.tsx frontend/package.json
git commit -m "feat(frontend): default scenario default-001 → xian-001

第一代场景已移除；LLMDrawer 与 dev 页的功能性引用、dashboard/MPC
placeholder 统一替换为 xian-001。
"
```

---

### Task 5: 脚本与文档收尾

**Files:**
- Modify: `scripts/technology_screening.py`（docstring）
- Modify: `CLAUDE.md:171`（404 排查示例）
- Modify: `pyproject.toml`（版本 bump）

- [ ] **Step 1: Fix technology_screening stale config path**

`scripts/technology_screening.py` docstring（L7）：

```diff
-        --config config/default-001.json \\
+        --config data/derived/xian-001/scenario.json \\
```

- [ ] **Step 2: Fix CLAUDE.md 404 example**

`CLAUDE.md` L171 行：

```diff
-| Scenario not found (404) | Scenario JSON filename differs from `meta.id` inside file (e.g. `default.json` vs `default-001`) | Rename files to match `meta.id`: `config/default-001.json` etc. |
+| Scenario not found (404) | Scenario JSON filename differs from `meta.id` inside file (e.g. `default.json` vs `xian-001`) | Rename files to match `meta.id`: `data/derived/xian-001/scenario.json` etc. |
```

- [ ] **Step 3: Bump backend version**

`pyproject.toml` L3：`version = "0.1.11"` → `version = "0.1.12"`

- [ ] **Step 4: Full lint + targeted test sweep**

Run:
```bash
uv run ruff check thermanexus/ tests/test_api/test_forge.py
uv run pytest tests/test_api/ tests/test_api_scenario.py tests/test_api_operation.py -q
```
Expected: ruff 无告警；pytest 全部通过

- [ ] **Step 5: Final first-gen reference sweep（排除历史文档）**

Run: `grep -rln "default-001\|small-city-clean-001\|southern-new-build-001" --include="*.py" --include="*.ts" --include="*.tsx" --include="*.yaml" . | grep -v node_modules | grep -v ".git/" | grep -v "docs/"`
Expected: 仅 `CLAUDE.md` 已修正后无输出；docs/ 下历史记录文档允许保留

- [ ] **Step 6: Commit**

```bash
git add scripts/technology_screening.py CLAUDE.md pyproject.toml
git commit -m "chore: fix stale config paths, bump version 0.1.12

technology_screening 示例配置指向已不存在的 config/default-001.json；
CLAUDE.md 404 排查示例改用 xian-001 与现行路径约定。
"
```

---

## 验收标准

- [ ] `POST /scenario/forge` 对西安返回 `{"scenarioId": "xian-001", "scenario": {...}}`，snake_case 草稿可直接 `POST /scenario` 保存
- [ ] 未 compose 城市 404；无效 builder 422；multi builder 走 MultiZoneBuilder
- [ ] 同 id 重复 `POST /scenario` 不再产生 registry 重复条目
- [ ] `data/derived/` 无第一代目录；`scenarios.yaml` 仅含 xian/chengdu/wuhan
- [ ] 前端零 default-001 引用，`tsc --noEmit` 通过
- [ ] 后端 ruff 干净，全部相关测试通过
