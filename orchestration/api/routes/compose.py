"""POST /scenario/compose — trigger an asynchronous composer run.

Composer is a synchronous, long-running function (minutes per city) that
writes directly to disk, so it must never block the event loop.  The endpoint
hands it to a background thread and returns a job id the client polls via
``GET /scenario/compose/{job_id}``.

Job state lives in a module-level registry (in-memory, per-process).  This is
intentionally simple — compose runs are offline, low-frequency, and the CLI
remains the primary interface.  A distributed task queue is out of scope.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from time import time
from typing import Any

from fastapi import APIRouter, HTTPException

from orchestration.api.schemas import (
    ComposeQueuedResponse,
    ComposeRequest,
    ComposeStatusResponse,
)

router = APIRouter(prefix="/scenario/compose", tags=["compose"])


@dataclass
class ComposeJob:
    """One compose run.  Mutated in-place by the background worker."""

    job_id: str
    city: str
    force: bool = False
    procedural_config: dict[str, Any] | None = None
    status: str = "queued"          # queued | running | completed | error
    created_at: float = field(default_factory=time)
    finished_at: float | None = None
    error: str | None = None
    result: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# In-memory job registry (single-process; not shared across workers).
# ---------------------------------------------------------------------------
_jobs: dict[str, ComposeJob] = {}
_lock = asyncio.Lock()


async def _run_compose_job(job: ComposeJob) -> None:
    """Background worker: run composer in a thread, then populate *job*."""
    # Lazy import — composer pulls in geopandas etc.  Importing at module
    # level would force those deps on every API startup even when compose is
    # never called.
    from composer.pipeline import compose_city

    job.status = "running"
    try:
        # Procedural city branch: generate synthetic city without real GIS
        if job.procedural_config is not None:
            from composer.procedural_city import (
                ProceduralCityConfig,
                generate_procedural_city,
            )

            config = ProceduralCityConfig.from_dict(
                job.procedural_config, city=job.city
            )
            data = await asyncio.to_thread(
                generate_procedural_city, config, verbose=False,
            )
            warnings: list[str] = []
            result: dict[str, Any] = {
                "warnings": warnings,
                "n_buildings": len(data.buildings_raw) if len(data.buildings_raw) > 0 else 0,
                "n_zones": len(data.parcels) if data.parcels else 0,
                "method": "procedural-6-stage",
                "city": job.city,
            }
        else:
            warnings = await asyncio.to_thread(
                compose_city, job.city, force=job.force,
            )
            result = {"warnings": warnings or []}

            # Surface a short summary from the freshly written meta.json so the
            # polling client can show progress/result without a separate fetch.
            try:
                import json
                from pathlib import Path

                meta_path = (
                    Path("data/composed/city") / job.city / f"{job.city}_meta.json"
                )
                if meta_path.exists():
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    zone_part = meta.get("zone_partition") or {}
                    result.update(
                        n_buildings=meta.get("n_buildings"),
                        n_zones=zone_part.get("n_zones"),
                        method=zone_part.get("method"),
                    )
            except Exception:
                # Summary is best-effort; never fail the job over it.
                pass

        job.result = result
        job.status = "completed"
    except Exception as exc:
        job.error = str(exc)
        job.status = "error"
    finally:
        job.finished_at = time()


@router.post("", response_model=ComposeQueuedResponse, status_code=202)
async def compose(req: ComposeRequest) -> ComposeQueuedResponse:
    """Queue a composer run for *city*.

    Returns 202 with a job id; poll ``GET /scenario/compose/{job_id}`` for
    progress.  Composer writes to ``data/composed/city/{city}/`` and is
    long-running — the response returns immediately.
    """
    job_id = str(uuid.uuid4())
    job = ComposeJob(
        job_id=job_id,
        city=req.city,
        force=req.force,
        procedural_config=req.procedural,
    )
    async with _lock:
        _jobs[job_id] = job
    # Fire-and-forget; the worker owns the job's lifecycle.
    asyncio.create_task(_run_compose_job(job))
    return ComposeQueuedResponse(job_id=job_id, status=job.status, city=job.city)


@router.get("/{job_id}", response_model=ComposeStatusResponse)
async def compose_status(job_id: str) -> ComposeStatusResponse:
    """Poll the status of a compose job."""
    async with _lock:
        job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(
            status_code=404, detail=f"Compose job '{job_id}' not found",
        )
    return ComposeStatusResponse(
        job_id=job.job_id,
        city=job.city,
        status=job.status,
        force=job.force,
        created_at=job.created_at,
        finished_at=job.finished_at,
        error=job.error,
        result=job.result,
    )
