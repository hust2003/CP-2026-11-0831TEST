"""场景 CRUD 端点 — 创建、读取、更新、删除、列表。

场景以 JSON 文件形式存储在 ``data/derived/{scenario_id}/scenario.json`` 中。
支持 JSON 和 YAML 输入/输出，通过 Content-Type / ``?format=yaml``。
"""

from __future__ import annotations

import functools
import json
import os
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import ValidationError

from contracts import ScenarioModel
from orchestration.api.routes._paths import scenario_path
from orchestration.api.schemas import (
    ScenarioCreateResponse,
    ScenarioMetaResponse,
    ScenarioUpdateResponse,
)

router = APIRouter(prefix="/scenario", tags=["scenario"])


def _validate_scenario_id(scenario_id: str) -> str:
    """Reject path traversal in scenario IDs."""
    if os.path.sep in scenario_id or scenario_id in (".", ".."):
        raise HTTPException(status_code=400, detail=f"Invalid scenario ID: '{scenario_id}'")
    return scenario_id


# --- Scenario registry (YAML manifest for discovery) ------------------------
# The registry is the single source of truth for GET /scenario (list).
# Full scenario content lives in data/derived/{scenario_id}/scenario.json.

def _registry_path() -> Path:
    """Resolve the registry file path.

    Overridable via ``THERMANEXUS_REGISTRY_PATH`` so tests can point at a
    temporary file instead of polluting the real ``data/config/scenarios.yaml``.
    """
    env = os.environ.get("THERMANEXUS_REGISTRY_PATH")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / "data" / "config" / "scenarios.yaml"


@functools.lru_cache(maxsize=1)
def _load_registry() -> list[ScenarioMetaResponse]:
    """Load and cache the scenario registry YAML.

    Cached so repeated list calls don't re-read disk; invalidated by
    ``_bump_registry_cache()`` after create/delete mutate the file.
    """
    path = _registry_path()
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    items = raw.get("scenarios", [])
    return [ScenarioMetaResponse(**it) for it in items]


def _bump_registry_cache() -> None:
    """Invalidate registry cache after mutating writes."""
    _load_registry.cache_clear()


def _write_registry(scenarios: list[ScenarioMetaResponse]) -> None:
    """Persist the registry back to YAML atomically, invalidating the cache."""
    path = _registry_path()
    data = {"scenarios": [s.model_dump() for s in scenarios]}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        yaml.dump(data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    tmp.replace(path)
    _bump_registry_cache()


def _load_scenario(scenario_id: str) -> ScenarioModel:
    path = scenario_path(_validate_scenario_id(scenario_id))
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found")
    return ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _save_scenario(scenario_id: str, data: dict[str, Any]) -> None:
    path = scenario_path(_validate_scenario_id(scenario_id))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _parse_body(body: bytes, content_type: str) -> Any:
    """Parse request body as YAML or JSON.  Raises HTTPException 422 on failure."""
    is_yaml = "x-yaml" in content_type or "application/yaml" in content_type
    try:
        return yaml.safe_load(body) if is_yaml else json.loads(body)
    except (json.JSONDecodeError, yaml.YAMLError) as e:
        raise HTTPException(status_code=422, detail=f"Failed to parse request body: {e}") from e


@router.get("", response_model=list[ScenarioMetaResponse])
async def list_scenarios() -> list[ScenarioMetaResponse]:
    """List all scenarios from the registry manifest (data/config/scenarios.yaml)."""
    return _load_registry()


@router.post("", response_model=ScenarioCreateResponse, status_code=200)
async def create_scenario(request: Request) -> ScenarioCreateResponse:
    """Create a new scenario from JSON or YAML body.

    Content-Type ``application/x-yaml`` triggers YAML parsing; otherwise JSON.
    """
    body = await request.body()
    raw = _parse_body(body, request.headers.get("content-type", ""))

    try:
        scenario = ScenarioModel.model_validate(raw)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=f"Invalid scenario: {e}") from e

    scenario_id = scenario.meta.id

    # Serialize to JSON for storage (Pydantic model_dump with aliases)
    _save_scenario(scenario_id, json.loads(scenario.model_dump_json(by_alias=True)))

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

    return ScenarioCreateResponse(id=scenario_id)


@router.get("/{scenario_id}", response_model=None)
async def get_scenario(
    scenario_id: str, fmt: str = Query("json", alias="format")
) -> dict[str, Any] | Response:
    """Get a scenario by ID. ``?format=yaml`` returns YAML."""
    scenario = _load_scenario(scenario_id)
    data: dict[str, Any] = json.loads(scenario.model_dump_json(by_alias=True))

    if fmt == "yaml":
        yaml_str = yaml.dump(data, allow_unicode=True, sort_keys=False)
        return Response(content=yaml_str, media_type="application/x-yaml")

    return data


@router.put("/{scenario_id}", response_model=ScenarioUpdateResponse)
async def update_scenario(scenario_id: str, request: Request) -> ScenarioUpdateResponse:
    """Update an existing scenario. Replaces the stored file entirely."""
    body = await request.body()
    raw = _parse_body(body, request.headers.get("content-type", ""))

    try:
        scenario = ScenarioModel.model_validate(raw)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=f"Invalid scenario: {e}") from e

    # The scenario_id in the path must match the body's meta.id
    if scenario.meta.id != scenario_id:
        raise HTTPException(
            status_code=400,
            detail=f"Path id '{scenario_id}' does not match body meta.id '{scenario.meta.id}'",
        )

    _save_scenario(scenario_id, json.loads(scenario.model_dump_json(by_alias=True)))

    return ScenarioUpdateResponse(status="ok")


@router.delete("/{scenario_id}", response_model=ScenarioUpdateResponse)
async def delete_scenario(scenario_id: str) -> ScenarioUpdateResponse:
    """Delete a scenario by ID."""
    path = scenario_path(_validate_scenario_id(scenario_id))
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found")
    path.unlink()

    # Sync to registry manifest
    registry = _load_registry()
    registry = [s for s in registry if s.id != scenario_id]
    _write_registry(registry)

    return ScenarioUpdateResponse(status="ok")
