"use client";

import { useEffect, useRef, useCallback } from "react";
import cytoscape, { type Core, type EdgeSingular } from "cytoscape";
import type { NetworkEditorProps, PipeDef } from "@/types/scenario";

export function NetworkEditor({
  zones,
  pipes,
  onPipesChange,
  violationHighlight,
}: NetworkEditorProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);

  // 初始化 Cytoscape（仅一次）——节点/边通过下方 effect 同步，避免重建丢失拖拽位置
  useEffect(() => {
    if (!containerRef.current) return;

    const cy = cytoscape({
      container: containerRef.current,
      elements: [],
      style: [
        {
          selector: ".zone",
          style: {
            "background-color": "#3b82f6",
            label: "data(label)",
            color: "var(--surface)",
            "font-size": "12px",
            "text-valign": "center",
            width: 60,
            height: 60,
          },
        },
        {
          selector: ".pipe",
          style: {
            width: 3,
            "line-color": "var(--muted)",
            "target-arrow-color": "var(--muted)",
            "target-arrow-shape": "triangle",
            "curve-style": "bezier",
            label: "data(label)",
            "font-size": "10px",
            "text-rotation": "autorotate",
          },
        },
        {
          selector: ".pipe.existing",
          style: {
            "line-color": "var(--foreground)",
            width: 4,
          },
        },
      ],
      layout: { name: "circle" },
    });

    cyRef.current = cy;

    return () => {
      cy.destroy();
    };
  }, []);

  // 同步 zones/pipes 变化（cy.json 保留用户拖拽后的位置）
  const zonesRef = useRef(zones);
  const pipesRef = useRef(pipes);
  zonesRef.current = zones;
  pipesRef.current = pipes;
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;

    const elements: cytoscape.ElementDefinition[] = [
      ...zones.map((z) => ({
        data: { id: z.id, label: z.name },
        classes: "zone",
      })),
      ...pipes.map((p) => ({
        // 用稳定 ID（基于端点）避免重复创建
        id: `${p.fromZone}-${p.toZone}`,
        data: {
          source: p.fromZone,
          target: p.toZone,
          label: `${p.lengthM}m`,
          lengthM: p.lengthM,
          diameterMm: p.diameterMm,
        },
        classes: p.isExisting ? "pipe existing" : "pipe",
      })),
    ];

    cy.json({ elements });
    cy.layout({ name: "circle" }).run();
  }, [zones, pipes]);

  // Violation highlight: colour edges red when their pipe is in violation
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !violationHighlight) return;

    cy.edges().forEach((edge: EdgeSingular) => {
      const key = `${edge.source().id()}→${edge.target().id()}`;
      const altKey = `${edge.target().id()}→${edge.source().id()}`;
      const isViolating = violationHighlight[key] || violationHighlight[altKey];
      edge.style("line-color", isViolating ? "#ef4444" : "var(--muted)");
    });
  }, [violationHighlight]);

  // Export current edges as PipeDef[] via onPipesChange
  const handleExport = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;

    const exported: PipeDef[] = cy.edges().map((edge: EdgeSingular) => {
      const source = edge.source().id();
      const target = edge.target().id();
      const data = edge.data();
      return {
        fromZone: source,
        toZone: target,
        lengthM: data.lengthM,
        diameterMm: data.diameterMm,
        isExisting: edge.hasClass("existing"),
        level: "primary" as const,
      };
    });

    onPipesChange(exported);
  }, [onPipesChange]);

  if (zones.length === 0 && pipes.length === 0) {
    return (
      <div className="relative">
        <div className="h-96 w-full rounded border bg-surface flex items-center justify-center">
          <p className="text-sm text-muted">
            暂无管网数据。在场景编辑器中添加区域和管段。
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="relative">
      <div ref={containerRef} className="h-96 w-full rounded border bg-surface" />
      <div className="mt-2 flex justify-end gap-2">
        <button
          type="button"
          onClick={handleExport}
          className="rounded bg-accent px-3 py-1 text-sm text-on-accent hover:opacity-90 transition-opacity"
        >
          导出管段
        </button>
      </div>
    </div>
  );
}
