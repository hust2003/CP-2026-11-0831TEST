# Remove Demo/Expert Mode Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 删除前端"演示/专家模式"概念——移除 TopBar 切换按钮、store 中的 `expertMode` 状态，并修正各 panel 中依赖该模式的行为（流速限值固定 3.0 m/s、技术选项改只读展示、删虚假文案与死代码）。

**Architecture:** 纯删除型重构，无新增逻辑。任务顺序按"先删消费方、后删 store"排列，保证每个 commit 后 `tsc --noEmit` 均通过（store 字段先删会破坏消费方编译）。规格文档：[2026-08-02-remove-demo-expert-mode-design.md](../specs/2026-08-02-remove-demo-expert-mode-design.md)。

**Tech Stack:** Next.js 16 / React 19 / Zustand (`store/useAppStore.ts`) / TypeScript。

**环境事实**（已核实）：
- `frontend/tsconfig.json` 只开了 `strict`，**未开** `noUnusedLocals`——删除未使用变量后 tsc 依然通过，所以"删除成功"的判据是 `grep` 零命中 + tsc 退出码 0，二者都要检查。
- 基线 `npx tsc --noEmit` 当前退出码 0。
- `frontend/package.json` 当前版本 `0.1.7`。
- 3.0 m/s 与后端四处默认一致（`thermanexus/api/schemas.py:389`、`optimization/solver.py:159`、`constraints/_network.py:79`、`physics/network.py:273`）。
- **行号说明**：各步骤标注的"第 N 行"是编辑前快照的行号；同一文件前序编辑后行号会偏移。所有编辑按**字符串精确匹配**执行（Edit 工具语义），行号仅供参考。

---

### Task 1: 清理 SolvePanel 虚假文案 + ValidatePanel 死代码

**Files:**
- Modify: `frontend/components/panels/SolvePanel.tsx:18,91-95`
- Modify: `frontend/components/panels/ValidatePanel.tsx:25`

- [ ] **Step 1: SolvePanel — 删除 expertMode selector**

Edit `frontend/components/panels/SolvePanel.tsx`，删除第 18 行：

```ts
  const expertMode = useAppStore((s) => s.expertMode);
```

（`useAppStore` import 保留——L17 的 `scenarioId` 仍在用。）

- [ ] **Step 2: SolvePanel — 删除虚假日志提示**

删除 [SolvePanel.tsx:91-95](frontend/components/panels/SolvePanel.tsx#L91-L95) 整个条件块：

```tsx
        {!expertMode && stages.length > 0 && (
          <p className="mt-1 text-[10px] text-muted">
            演示模式：日志折叠 · 专家模式可展开复制
          </p>
        )}
```

日志保持全量展示，无其他改动。

- [ ] **Step 3: ValidatePanel — 删除死代码**

Edit `frontend/components/panels/ValidatePanel.tsx`，删除第 25 行：

```ts
  const expertMode = useAppStore((s) => s.expertMode);
```

（`useAppStore` import 保留——L21–24 的 selector 仍在用。）

- [ ] **Step 4: 验证 tsc 通过**

Run: `cd frontend && npx tsc --noEmit`
Expected: 退出码 0，无输出。

- [ ] **Step 5: Commit**

```bash
git add frontend/components/panels/SolvePanel.tsx frontend/components/panels/ValidatePanel.tsx
git commit -m "refactor(frontend): remove demo-mode log hint and dead expertMode in solve/validate panels"
```

---

### Task 2: TopologyPanel 流速限值固定为 3.0 m/s

**Files:**
- Modify: `frontend/components/panels/TopologyPanel.tsx:21,75-81`

- [ ] **Step 1: 删除 expertMode selector**

Edit `frontend/components/panels/TopologyPanel.tsx`，删除第 21 行：

```ts
  const expertMode = useAppStore((s) => s.expertMode);
```

（`useAppStore` import 保留——L16–17、20、22–23 的 selector 仍在用。）

- [ ] **Step 2: 固定 velocityLimitMS**

将 `handleRunHydraulic` 中（[TopologyPanel.tsx:77-81](frontend/components/panels/TopologyPanel.tsx#L77-L81)）：

```ts
    void runHydraulicStream(scenarioId, {
      velocityLimitMS: expertMode ? 3.0 : 0.5, // demo: stricter design standard → visible red→green
      onFrame: () => {},
    });
```

替换为：

```ts
    void runHydraulicStream(scenarioId, {
      // 与后端默认值一致 (thermanexus/api/schemas.py: velocity_limit_m_s=3.0)
      velocityLimitMS: 3.0,
      onFrame: () => {},
    });
```

- [ ] **Step 3: 验证 tsc 通过**

Run: `cd frontend && npx tsc --noEmit`
Expected: 退出码 0，无输出。

- [ ] **Step 4: Commit**

```bash
git add frontend/components/panels/TopologyPanel.tsx
git commit -m "refactor(frontend): fix hydraulic velocity limit to backend default 3.0 m/s"
```

---

### Task 3: PreparePanel 统一为全功能行为

**Files:**
- Modify: `frontend/components/panels/PreparePanel.tsx:40,126,133-135,139-168`

- [ ] **Step 1: 删除 expertMode selector**

Edit `frontend/components/panels/PreparePanel.tsx`，删除第 40 行：

```ts
  const expertMode = useAppStore((s) => s.expertMode);
```

（`useAppStore` import 保留——L39、41–43 的 selector 仍在用。）

- [ ] **Step 2: 碳价滑块细调 + 删提示**

将（[PreparePanel.tsx:122-135](frontend/components/panels/PreparePanel.tsx#L122-L135)）：

```tsx
          type="range"
          min={0}
          max={500}
          step={expertMode ? 1 : 25}
```

替换为：

```tsx
          type="range"
          min={0}
          max={500}
          step={1}
```

并删除紧随其后的整个提示块：

```tsx
        {!expertMode && (
          <p className="text-[10px] text-muted">演示模式：粗粒度调节</p>
        )}
```

- [ ] **Step 3: 技术选项改为只读展示**

将整个技术选项卡片（[PreparePanel.tsx:139-168](frontend/components/panels/PreparePanel.tsx#L139-L168)）：

```tsx
      {/* ── Technology options ── */}
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">技术选项</h3>
        {enabledSources.length > 0 ? (
          <div className="space-y-1">
            {enabledSources.map((id) => (
              <label key={id} className="flex items-center gap-2 text-xs">
                <input
                  type="checkbox"
                  defaultChecked
                  disabled={!expertMode}
                  className="accent-emerald-500"
                />
                <span>{TECH_LABELS[id] ?? id}</span>
                {!expertMode && (
                  <span className="ml-auto text-[10px] text-muted">只读</span>
                )}
              </label>
            ))}
          </div>
        ) : (
          <p className="text-xs text-muted">
            加载场景后显示可用技术（后端离线时不可用）
          </p>
        )}
        {expertMode && (
          <p className="mt-2 text-[10px] text-muted">
            专家模式：可切换（本地态，将应用于下次求解）
          </p>
        )}
      </div>
```

替换为（纯展示，绿色勾 + 名称，`enabledSources` 逻辑不变）：

```tsx
      {/* ── Technology options (read-only) ── */}
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">技术选项</h3>
        {enabledSources.length > 0 ? (
          <div className="space-y-1">
            {enabledSources.map((id) => (
              <p key={id} className="flex items-center gap-2 text-xs">
                <span className="text-emerald-400">✓</span>
                <span>{TECH_LABELS[id] ?? id}</span>
              </p>
            ))}
          </div>
        ) : (
          <p className="text-xs text-muted">
            加载场景后显示可用技术（后端离线时不可用）
          </p>
        )}
      </div>
```

- [ ] **Step 4: 验证 tsc 通过**

Run: `cd frontend && npx tsc --noEmit`
Expected: 退出码 0，无输出。

- [ ] **Step 5: Commit**

```bash
git add frontend/components/panels/PreparePanel.tsx
git commit -m "refactor(frontend): unify prepare panel to full-feature behavior (fine slider, read-only tech list)"
```

---

### Task 4: TopBar 移除模式切换按钮

**Files:**
- Modify: `frontend/components/nav/TopBar.tsx:13-14,32-39`

- [ ] **Step 1: 删除 expertMode selector**

Edit `frontend/components/nav/TopBar.tsx`，删除第 13–14 行：

```ts
  const expertMode = useAppStore((s) => s.expertMode);
  const toggleExpertMode = useAppStore((s) => s.toggleExpertMode);
```

（`useAppStore` import 保留——L12 的 `scenarioId` 仍在用。）

- [ ] **Step 2: 删除按钮 JSX**

将（[TopBar.tsx:32-46](frontend/components/nav/TopBar.tsx#L32-L46)）：

```tsx
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={toggleExpertMode}
          className="select-none rounded bg-surface-2 px-2 py-0.5 text-[10px] tracking-widest text-muted hover:text-foreground"
        >
          {expertMode ? "🔬 专家" : "🎯 演示"}
        </button>
        <span className="font-mono text-xs text-muted">
          {scenarioId ?? "未选场景"}
        </span>
        <span className="select-none rounded bg-surface-2 px-2 py-0.5 font-mono text-[10px] tracking-widest text-muted">
          {APP_VERSION}
        </span>
      </div>
```

替换为（保留场景 ID + 版本号，仅删按钮）：

```tsx
      <div className="flex items-center gap-3">
        <span className="font-mono text-xs text-muted">
          {scenarioId ?? "未选场景"}
        </span>
        <span className="select-none rounded bg-surface-2 px-2 py-0.5 font-mono text-[10px] tracking-widest text-muted">
          {APP_VERSION}
        </span>
      </div>
```

- [ ] **Step 3: 验证 tsc 通过**

Run: `cd frontend && npx tsc --noEmit`
Expected: 退出码 0，无输出。

- [ ] **Step 4: Commit**

```bash
git add frontend/components/nav/TopBar.tsx
git commit -m "refactor(frontend): remove demo/expert mode toggle from top bar"
```

---

### Task 5: store 移除 expertMode 状态 + 版本号 bump

**Files:**
- Modify: `frontend/store/useAppStore.ts:81-82,113,167,199,227`
- Modify: `frontend/package.json:3`

- [ ] **Step 1: 删除接口字段与注释**

Edit `frontend/store/useAppStore.ts`，删除（L81–82）：

```ts
  // Mode
  expertMode: boolean;
```

- [ ] **Step 2: 删除接口方法**

删除第 113 行：

```ts
  toggleExpertMode: () => void;
```

- [ ] **Step 3: 删除初始值**

删除第 167 行（"// Mode" 注释下方）：

```ts
  expertMode: false,
```

- [ ] **Step 4: 删除 action**

删除第 199 行：

```ts
  toggleExpertMode: () => set((state) => ({ expertMode: !state.expertMode })),
```

- [ ] **Step 5: 删除 reset() 中的重置**

删除第 227 行：

```ts
      expertMode: false,
```

- [ ] **Step 6: 版本号 bump**

Edit `frontend/package.json`：

```json
  "version": "0.1.7",
```

→

```json
  "version": "0.1.8",
```

（纯前端改动，pyproject.toml 不动。）

- [ ] **Step 7: 全量验证**

Run（注意 grep 用**绝对路径**，防止在 `cd frontend` 后误搜 `frontend/frontend/` 造成假通过）：
```bash
cd /home/ZWZ/ZWZ/CP-202611/frontend && npx tsc --noEmit && echo TSC-OK
cd /home/ZWZ/ZWZ/CP-202611 && grep -rn "expertMode\|toggleExpertMode" frontend/ --include="*.ts" --include="*.tsx" | grep -v node_modules || echo GREP-OK
cd /home/ZWZ/ZWZ/CP-202611 && grep -rn "演示模式\|专家模式" frontend/ --include="*.tsx" | grep -v node_modules || echo GREP2-OK
```
Expected:
- `TSC-OK`
- `GREP-OK`（零命中——store 字段与全部消费方均已删除）
- `GREP2-OK`（零命中——`DemoDataLoader.tsx` 的"演示数据模式"banner 不含相邻"演示模式"四字，不会误报）

- [ ] **Step 8: Commit**

```bash
git add frontend/store/useAppStore.ts frontend/package.json
git commit -m "refactor(frontend): remove expertMode state from app store, bump to 0.1.8"
```

---

### Task 6: 最终回归验证

- [ ] **Step 1: 前端完整检查**

Run（绝对路径，防止 `cd` 后 grep 误搜子目录）：
```bash
cd /home/ZWZ/ZWZ/CP-202611/frontend && npx tsc --noEmit && echo TSC-OK
```
Expected: `TSC-OK`

Run:
```bash
cd /home/ZWZ/ZWZ/CP-202611 && grep -rn "expertMode\|toggleExpertMode" frontend/ --include="*.ts" --include="*.tsx" | grep -v node_modules || echo GREP-OK
```
Expected: `GREP-OK`

- [ ] **Step 2: 手动冒烟（可选但推荐）**

启动 `cd frontend && npm run dev`，打开首页 → 顶部栏确认无"🎯 演示 / 🔬 专家"按钮、场景 ID 与版本号正常显示；进入 `/prepare` 确认碳价滑块可细调、技术选项为绿色勾列表（无 checkbox）；`/solve` 日志区无"演示模式"提示。

- [ ] **Step 3: 确认提交历史**

Run: `git log --oneline -6`
Expected: 依次看到 Task 1–5 的 5 个 commit（最新为 bump 那条）。
