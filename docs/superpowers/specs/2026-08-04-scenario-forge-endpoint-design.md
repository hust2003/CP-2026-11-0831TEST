# 设计文档：POST /scenario/forge — forge 草稿生成端点

日期：2026-08-04 · 范围：thermanexus/api/ 后端改动 + 第一代场景移除（前端仅默认场景字符串替换，无新 UI）

## 背景与动机

scenario.json 产出链存在缺口：`POST /scenario/compose` 只跑 composer（城市物理数据），不触发 forge，API 用户永远拿不到 scenario.json（当前只能手工跑脚本调 `build_scenario_from_composer`）。

产出者归属的语义分析（与用户确认）：

| 层 | 性质 | 生命周期 |
|---|---|---|
| composer 产出 | **静态**（建筑/道路/地块物理事实） | 交付期跑一次固定 |
| forge 生成 | **动态草稿**（技术选型、源站、管径、利旧策略——规划决策） | 可按需重新生成 |
| scenario.json | **用户所有**（可在网页端编辑：`PUT /scenario`） | 编辑 → 重跑优化/仿真 |

**决策**：forge 不应当作 compose 的静默副作用（方案 A 被否），而应是用户可见的显式动作。新增独立端点 `POST /scenario/forge`：从 composer 产出生成**可编辑草稿**（不落盘、不注册），由用户通过现有 `POST /scenario` 保存动作产出正式 scenario.json。语义一句话：**composer 产静态底料，forge 产可编辑草稿，用户保存动作产出正式 scenario.json**。

**第一代场景完全移除**（用户确认，2026-08-04）：default-001 / small-city-clean-001 / southern-new-build-001 为 2026-06-13 手工撰写、无生成器；`compose → forge → 用户保存` 是唯一正式的 scenario.json 产出路径。第一代场景**不保留**——文件、registry 条目、引用全部清除，前端默认场景替换为 xian-001（详见下文"第一代场景移除"一节）。

已确认的设计决策：
- 触发位置：独立端点（非 compose job 串联）
- builder：请求可配置 `"single" | "multi"`，默认 `"single"`（与 xian-001 现状一致）
- 草稿语义：forge 只返回不落盘；幂等/冲突问题由 `POST /scenario` 保存侧消解
- 范围：只做 API，不含前端按钮（后续迭代）

## 端点契约

**`POST /scenario/forge`**

```
Request:  {"city": "西安", "builder": "single"}
Response: {
    "scenario_id": "xian-001",       # forge 已生成的 meta.id（_city_slug(city) + "-001"）
    "scenario": ScenarioModel        # 可编辑草稿（前端预览/修改后 POST /scenario 保存）
}
```

**错误处理**：
- `city` 未 compose（`is_city_composed()` 为 False）→ **404**，detail 提示先调 `/scenario/compose`
- `builder` 非 `single`/`multi` → **422**
- forge 构建失败 → **500** + logging

## 实现

### 1. `thermanexus/api/schemas.py` — 新增 schema

- `ForgeRequest(BaseModel)`：`city: str`、`builder: Literal["single", "multi"] = "single"`，`model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)`（风格与 `ComposeRequest` 一致）
- `ForgeResponse(BaseModel)`：`scenario_id: str`、`scenario: ScenarioModel`，同样 camelCase 配置。不含 warnings 字段——`build_scenario_from_composer` 当前无警告机制，无生产者则不加（YAGNI）

### 2. `thermanexus/api/routes/forge.py` — 新端点（新建）

`APIRouter(tags=["forge"])`，handler 流程：

1. `from composer.pipeline import is_city_composed`（lazy import，与 compose.py 一致——geopandas 等重依赖不拖慢启动）
2. `is_city_composed(city)` 为 False → `HTTPException(404)`
3. builder 映射：`"single" → SingleZoneBuilder`，`"multi" → MultiZoneBuilder`（`thermanexus.forge.scenario_builder` lazy import）
4. `scenario = build_scenario_from_composer(city, builder=builder)` → `ScenarioModel`
5. 返回 `ForgeResponse(scenario_id=scenario.meta.id, scenario=scenario)`

**不落盘、不注册**——保存动作由 `POST /scenario` 负责。

### 3. `thermanexus/api/main.py` — 注册 router

`from thermanexus.api.routes.forge import router as forge_router` + `app.include_router(forge_router)`（compose_router 旁）。

### 4. `thermanexus/api/routes/scenario.py` — registry 去重小修

`POST /scenario` 保存时若 registry 已有同 id 条目，**更新该条目**而非追加重复项（当前行为会追加重复 registry 条目 + 静默覆盖文件）。草稿保存必经此路，重复 forge 同城市会撞 id，此修正是该流程正确性的前提。文件覆盖行为不变（`_save_scenario` 不动）。

## 测试

`tests/test_forge_route.py`（用现有 `data/composed/city/西安` 真实产出，不 mock）：

| 用例 | 断言 |
|---|---|
| 未 compose 城市 | 404 |
| 西安 + single | 200，`scenario.meta.id == "xian-001"`，ScenarioModel 校验通过 |
| builder=multi | MultiZoneBuilder 分支被调用（mock） |
| 无效 builder | 422 |
| registry 去重 | 连续两次 POST /scenario 同 id → registry 仅一条 |

## 文档

`thermanexus/api/CLAUDE.md` 端点表补 `POST /scenario/forge` 一行 + 契约段落。

## 第一代场景移除

完全删除第一代手工场景（default-001 / small-city-clean-001 / southern-new-build-001），替换为 xian-001（已有 5+ 测试使用的标准场景）：

| 位置 | 改动 |
|---|---|
| `data/derived/{default-001,small-city-clean-001,southern-new-build-001}/` | 整目录删除（scenario.json 及缓存） |
| `data/config/scenarios.yaml` | 移除 3 个 registry 条目 |
| `frontend/components/nav/LLMDrawer.tsx:30` | `scenarioId="default-001"` → `"xian-001"`（功能性） |
| `frontend/app/dev/page.tsx:77` | probe `{id}` 替换值 → `"xian-001"`（功能性） |
| `frontend/app/dashboard/page.tsx:158` | placeholder "如 default-001" → "如 xian-001" |
| `frontend/app/mpc/page.tsx:199` | placeholder → "xian-001" |
| `tests/test_integration/test_reuse_e2e.py:17,53` | `_SCENARIO` 路径 → xian-001 |
| `tests/test_api_operation.py:19` | `SCENARIO_ID` → xian-001 |
| `tests/test_thermasim/test_api_simulate.py:117` | `scenario_id: "default-001"` → xian-001（按该测试的实际路径约定适配） |
| `scripts/technology_screening.py` docstring | `--config config/default-001.json`（本就失效的路径）→ `data/derived/xian-001/scenario.json` |
| `CLAUDE.md:171` | 404 排查示例 `default-001` → `xian-001` |
| 历史 docs/plans/specs | **不动**（历史记录） |

## 范围外（后续迭代）

- 前端"从城市生成场景"按钮（compose 页面：forge → 编辑 → 保存）
- 子项目 2（MPC ↔ thermasim 联动接通）、子项目 3（配置集中/去硬编码）
