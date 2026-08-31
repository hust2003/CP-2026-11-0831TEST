"use client";

import { useState, useEffect, useCallback } from "react";
import type { ScenarioMeta } from "@/types/scenario";
import { deleteScenario } from "@/lib/api";
import { useAppStore } from "@/store/useAppStore";
import { loadScenarioList } from "@/store/asyncActions";

interface Props {
  /** 点击"编辑"按钮的回调（导航到编辑器） */
  onEdit: (id: string) => void;
  /** 点击"新建场景"按钮的回调 */
  onCreate: () => void;
}

/**
 * 场景列表——读全局缓存的场景列表（TopBar 一次性加载），删除 + JSON 上传。
 * 用于数据中枢页（/data）的"场景列表"标签。
 */
export function ScenarioList({ onEdit, onCreate }: Props) {
  const scenarios = useAppStore((s) => s.scenarioList);
  const [error, setError] = useState<string | null>(null);

  // 确保全局列表已加载（TopBar 通常已加载，此处为兜底）
  useEffect(() => {
    if (scenarios.length === 0) loadScenarioList();
  }, [scenarios.length]);

  const refreshList = useCallback(() => {
    loadScenarioList().catch(() => {});
  }, []);

  const handleDelete = async (id: string) => {
    if (!confirm(`确定删除场景 "${id}"？`)) return;
    try {
      await deleteScenario(id);
      refreshList();
    } catch (e) {
      setError(e instanceof Error ? e.message : "删除失败");
    }
  };

  const handleJSONUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const { createScenario } = await import("@/lib/api");
        const scenario = JSON.parse(reader.result as string) as Parameters<typeof createScenario>[0];
        await createScenario(scenario);
        refreshList();
      } catch (err) {
        setError(err instanceof Error ? err.message : "JSON 解析失败");
      }
    };
    reader.readAsText(file);
    e.target.value = "";
  };

  return (
    <div>
      {error && <div className="error-box mb-4">{error}</div>}

      <div className="mb-6 flex items-center justify-between">
        <h2 className="text-lg font-semibold text-foreground">场景列表</h2>
        <div className="flex gap-3">
          <label className="cursor-pointer rounded-md bg-surface px-4 py-2 text-sm text-foreground hover:bg-surface-hover transition-colors">
            上传 JSON
            <input type="file" accept=".json" onChange={handleJSONUpload} className="hidden" />
          </label>
          <button
            onClick={onCreate}
            className="rounded-md bg-accent px-4 py-2 text-sm text-on-accent hover:opacity-90 transition-opacity"
          >
            新建场景
          </button>
        </div>
      </div>

      {scenarios.length === 0 ? (
        <p className="text-muted">暂无场景。点击"新建场景"或上传 JSON 文件。</p>
      ) : (
        <div className="grid grid-cols-1 gap-3">
          {scenarios.map((s) => (
            <div
              key={s.id}
              className="flex items-center justify-between rounded-lg border border-border bg-surface/60 p-4 transition-colors hover:border-border-strong"
            >
              <div className="min-w-0 flex-1">
                <h3 className="truncate font-semibold text-foreground">{s.name}</h3>
                <p className="truncate text-sm text-muted">{s.id} · {s.description}</p>
                {s.tags.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {s.tags.map((t) => (
                      <span key={t} className="rounded bg-accent-soft px-2 py-0.5 text-xs text-accent">
                        {t}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <div className="ml-3 flex shrink-0 gap-2">
                <button
                  onClick={() => onEdit(s.id)}
                  className="text-accent hover:underline text-sm"
                >
                  编辑
                </button>
                <button
                  onClick={() => handleDelete(s.id)}
                  className="text-accent hover:underline text-sm opacity-60"
                >
                  删除
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
