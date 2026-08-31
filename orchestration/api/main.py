"""orchestration.api.main — 唯一后端 FastAPI 应用（编排层 HTTP 壳）。

前端只接入本服务（:8002）。所有计算委托 core/ + thermanexus/ + thermasim/。
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

# 让 thermanexus/thermasim/orchestration 各模块的 logger.info 进度在
# uvicorn 日志中可见（uvicorn 默认不配置根 logger——info 会被丢弃）。
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Startup: load ONNX models. Shutdown: release sessions.

    ONNX model absence does not block startup — LP fallback is always available.
    """
    app.state.forecast_session = None
    app.state.policy_session = None

    try:
        import onnxruntime as ort
    except ModuleNotFoundError:
        app.state.forecast_session = None
        app.state.policy_session = None
    else:
        model_dir = os.environ.get("THERMANEXUS_MODEL_DIR", "./models/")
        forecast_path = os.path.join(model_dir, "load_forecast.onnx")
        policy_path = os.path.join(model_dir, "mpc_policy.onnx")

        if os.path.isfile(forecast_path):
            app.state.forecast_session = ort.InferenceSession(forecast_path)
        if os.path.isfile(policy_path):
            app.state.policy_session = ort.InferenceSession(policy_path)

    yield

    # Release ONNX sessions on shutdown
    del app.state.forecast_session
    del app.state.policy_session


app = FastAPI(
    title="ThermaNexus Orchestration API",
    version="0.1.0",
    description="城镇供热源网荷储自适应规划寻优平台 — 唯一后端服务（编排层）",
    lifespan=lifespan,
    docs_url=None,   # 禁用默认 CDN-based Swagger UI —— 自定义本地版本（见底部）
    redoc_url=None,  # 禁用默认 CDN-based Redoc —— 自定义本地版本（见底部）
)

# 本地静态资源（swagger-ui + redoc）—— 离线可用，零 CDN 依赖
_STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static/docs-assets", StaticFiles(directory=_STATIC_DIR), name="docs-assets")

# CORS: allow Next.js dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers（compose/forge/simulate 等字面路由先于 scenario 参数化路由——
# /scenario/compose、/scenario/forge、/scenario/generate 不被 /scenario/{scenario_id} 捕获）
from orchestration.api.routes.analysis import router as analysis_router  # noqa: E402
from orchestration.api.routes.compare import router as compare_router  # noqa: E402
from orchestration.api.routes.compose import router as compose_router  # noqa: E402
from orchestration.api.routes.diagnostics import router as diagnostics_router  # noqa: E402
from orchestration.api.routes.forge import router as forge_router  # noqa: E402
from orchestration.api.routes.hydraulic import router as hydraulic_router  # noqa: E402
from orchestration.api.routes.llm import router as llm_router  # noqa: E402
from orchestration.api.routes.mpc import router as mpc_router  # noqa: E402
from orchestration.api.routes.network import router as network_router  # noqa: E402
from orchestration.api.routes.operation import router as operation_router  # noqa: E402
from orchestration.api.routes.optimize import router as optimize_router  # noqa: E402
from orchestration.api.routes.pareto import router as pareto_router  # noqa: E402
from orchestration.api.routes.pipeline import router as pipeline_router  # noqa: E402
from orchestration.api.routes.scenario import router as scenario_router  # noqa: E402
from orchestration.api.routes.sensitivity import router as sensitivity_router  # noqa: E402
from orchestration.api.routes.simulate import router as simulate_router  # noqa: E402
from orchestration.api.routes.validate import router as validate_router  # noqa: E402

app.include_router(compose_router)
app.include_router(forge_router)
app.include_router(simulate_router)
app.include_router(analysis_router)
app.include_router(compare_router)
app.include_router(diagnostics_router)
app.include_router(hydraulic_router, prefix="/hydraulic", tags=["hydraulic"])
app.include_router(scenario_router)
app.include_router(optimize_router)
app.include_router(operation_router)
app.include_router(pipeline_router)
app.include_router(pareto_router)
app.include_router(sensitivity_router)
app.include_router(mpc_router)
app.include_router(network_router)
app.include_router(llm_router)
app.include_router(validate_router, prefix="/validate", tags=["validate"])


@app.get("/health")
async def health() -> dict[str, str]:
    """Health check — returns ok if the server is running."""
    return {"status": "ok"}


# ── 本地 Swagger UI + Redoc（零 CDN 依赖，离线可用） ──────────────────

def _swagger_ui_html() -> str:
    return """
    <!DOCTYPE html>
    <html>
    <head>
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <link type="text/css" rel="stylesheet" href="/static/docs-assets/swagger-ui/swagger-ui.css">
    <link rel="shortcut icon" href="https://fastapi.tiangolo.com/img/favicon.png">
    <title>ThermaNexus Orchestration API - Swagger UI</title>
    </head>
    <body>
    <div id="swagger-ui"></div>
    <script src="/static/docs-assets/swagger-ui/swagger-ui-bundle.js"></script>
    <script src="/static/docs-assets/swagger-ui/swagger-ui-standalone-preset.js"></script>
    <script>
    const ui = SwaggerUIBundle({
        url: '/openapi.json',
        dom_id: '#swagger-ui',
        layout: 'BaseLayout',
        deepLinking: true,
        presets: [SwaggerUIBundle.presets.apis, SwaggerUIStandalonePreset],
        layout: 'StandaloneLayout'
    })
    </script>
    </body>
    </html>
    """


def _redoc_html() -> str:
    return """
    <!DOCTYPE html>
    <html>
    <head>
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ThermaNexus Orchestration API - ReDoc</title>
    <style>body { margin: 0; }</style>
    </head>
    <body>
    <redoc spec-url='/openapi.json'></redoc>
    <script src="/static/docs-assets/redoc/redoc.standalone.js"></script>
    </body>
    </html>
    """


@app.get("/docs", include_in_schema=False)
async def custom_swagger() -> HTMLResponse:
    """Swagger UI — 本地资源，离线可用。"""
    return HTMLResponse(content=_swagger_ui_html())


@app.get("/redoc", include_in_schema=False)
async def custom_redoc() -> HTMLResponse:
    """ReDoc — 本地资源，离线可用。"""
    return HTMLResponse(content=_redoc_html())
