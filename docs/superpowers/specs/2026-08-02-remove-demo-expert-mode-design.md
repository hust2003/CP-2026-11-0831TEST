# 设计文档：删除前端演示/专家模式概念

日期：2026-08-02 · 范围：frontend/ 纯前端重构，不涉及后端与跨栈契约

## 背景与动机

TopBar 的 "🎯 演示 / 🔬 专家" 切换按钮（`store/useAppStore.ts` 的 `expertMode`）实际未承载任何有价值的职责：

| 位置 | 模式差异 | 问题 |
|---|---|---|
| PreparePanel 碳价滑块 | step 25（演示）/ 1（专家） | 仅手感差异 |
| PreparePanel 技术勾选 | 演示禁用 / 专家可勾 | checkbox 为 `defaultChecked` 未绑定状态，勾了不生效 |
| TopologyPanel 水力校核 | 流速限值 0.5（演示）/ 3.0（专家） | 0.5 为纯演示 hack（注释自认 "visible red→green"），且与前端自己的利用率表（用 3.0）矛盾 |
| SolvePanel 日志 | 提示"日志折叠 / 可展开复制" | 虚假文案——日志两种模式均全量展示 |
| ValidatePanel | — | `expertMode` 读取后从未使用（死代码） |

模式概念无文档记录设计意图，`reset()` 还会将其重置。

**决策**：直接删除模式概念，统一为一个全功能界面（用户已确认）。

**流速值来源核实**：3.0 m/s 为后端硬编码工程默认值（schemas.py / solver.py / _network.py / physics/network.py 四处默认 3.0），源自城镇供热管网设计常规取值（CJJ/T 34 一次网主干线 2–3.5 m/s），不在场景 JSON 中；0.5 m/s 为前端编造的演示值，无工程依据。固定传 3.0 与后端默认、利用率表计算全部一致。

## 改动清单

### 1. `store/useAppStore.ts` — 移除模式状态

- 删除接口字段 `expertMode: boolean;`（约 L82）
- 删除接口方法 `toggleExpertMode: () => void;`（约 L113）
- 删除初始值 `expertMode: false,`（约 L167）
- 删除 action `toggleExpertMode: () => set(...)`（约 L199）
- 删除 `reset()` 中的 `expertMode: false,`（约 L227）

### 2. `components/nav/TopBar.tsx` — 移除切换按钮

- 删除 `expertMode` / `toggleExpertMode` selector（L13–14）
- 删除按钮 JSX（L33–39，含 `{expertMode ? "🔬 专家" : "🎯 演示"}`）
- 顶栏保留：品牌 + 场景 ID + 版本号

### 3. `components/panels/PreparePanel.tsx` — 统一为全功能行为

- 删除 `expertMode` selector（L40）
- 碳价滑块：`step` 固定为 `1`（L126），删除"演示模式：粗粒度调节"提示（L133–135）
- 技术选项区：改为**只读展示** enabled 技术（绿色勾 ✓ + `TECH_LABELS` 名称，保留 `enabledSources` 逻辑，L141–157 的 checkbox 交互删除），删除"只读"标签（L152–154）与"专家模式：可切换"提示（L163–167）

### 4. `components/panels/TopologyPanel.tsx` — 流速限值固定

- 删除 `expertMode` selector（L21）
- `velocityLimitMS` 固定为 `3.0`（L78），删除 hack 注释

### 5. `components/panels/SolvePanel.tsx` — 删除虚假文案

- 删除 `expertMode` selector（L18）
- 删除日志区"演示模式：日志折叠 · 专家模式可展开复制"提示（L91–95）；日志保持全量展示

### 6. `components/panels/ValidatePanel.tsx` — 删除死代码

- 删除未使用的 `expertMode` 读取（L25）

## 明确不做

- `components/demo/DemoDataLoader.tsx` 的"演示数据模式"banner：后端离线 fallback 逻辑，与模式概念无关，保留
- `/mpc` "MPC 演示" 页面与 `dev-hub` 标签：产品命名，保留
- 后端 `velocity_limit_m_s` 参数与默认值：不动，前端固定传 3.0 与之等价

## 验证

1. `cd frontend && npx tsc --noEmit` 零错误
2. `grep -rn "expertMode\|toggleExpertMode" frontend/` 零命中（排除 node_modules）
3. `grep -rn "演示模式\|专家模式" frontend/` 仅剩 DemoDataLoader 的"演示数据模式"（离线 fallback 文案）
4. 按仓库约定"bump version on every functional change"：删除用户可见的模式切换属 functional change，bump `frontend/package.json` patch 版本（本次为纯前端改动，pyproject.toml 不动）

## 测试

无新增测试需求。现有契约测试（`npx tsc --noEmit`、前端测试）覆盖此改动路径；删除即不产生新的行为面。
