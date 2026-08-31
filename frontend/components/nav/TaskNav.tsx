"use client";

import { useEffect } from "react";
import { useRouter, usePathname } from "next/navigation";
import { useAppStore, type Tab } from "@/store/useAppStore";

interface NavItem {
  id: Tab | "data" | "optimize" | "dashboard" | "mpc";
  label: string;
  icon: string;
  /** 路由路径；workflow tabs 用 "/" + id，其余用实际路径 */
  href: string;
  /** 是否走 store.activeTab（workflow tabs） */
  isWorkflow?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  // ── 视图 ──
  { id: "data", label: "数据", icon: "🗃", href: "/data" },
  { id: "optimize", label: "优化", icon: "⚡", href: "/optimize" },
  { id: "dashboard", label: "仪表盘", icon: "📊", href: "/dashboard" },
  { id: "mpc", label: "MPC", icon: "🎛", href: "/mpc" },
  // ── 工作流 ──
  { id: "prepare", label: "准备", icon: "📋", href: "/prepare", isWorkflow: true },
  { id: "topology", label: "拓扑", icon: "🔧", href: "/topology", isWorkflow: true },
  { id: "solve", label: "求解", icon: "⚙️", href: "/solve", isWorkflow: true },
  { id: "plan", label: "方案", icon: "📐", href: "/plan", isWorkflow: true },
  { id: "validate", label: "校验", icon: "✅", href: "/validate", isWorkflow: true },
];

/**
 * 统一导航——桌面端左侧栏 + 移动端底部栏。

 * 工作流 tabs（prepare/topology/solve/plan/validate）走 store.activeTab；
 * 视图页面（scenario/optimize/dashboard/mpc）走 pathname 匹配。
 * 布局层（app/layout.tsx）根据屏幕尺寸决定渲染方向。
 */
export function TaskNav({ variant = "both" }: { variant?: "desktop" | "mobile" | "both" }) {
  const router = useRouter();
  const pathname = usePathname();
  const activeTab = useAppStore((s) => s.activeTab);
  const setTab = useAppStore((s) => s.setTab);

  // 同步 store.activeTab 与当前路径（首次渲染 / 浏览器前进后退）
  useEffect(() => {
    const match = NAV_ITEMS.find((n) => n.isWorkflow && pathname === `/${n.id}`);
    if (match) setTab(match.id as Tab);
  }, [pathname, setTab]);

  const handleClick = (item: NavItem) => {
    if (item.isWorkflow) {
      setTab(item.id as Tab);
      router.push(item.href);
    } else {
      router.push(item.href);
    }
  };

  const isActive = (item: NavItem) => {
    if (item.isWorkflow) return item.id === activeTab;
    if (item.href === "/") return pathname === "/";
    return pathname === item.href || pathname.startsWith(`${item.href}/`);
  };

  return (
    <>
      {/* 桌面端：左侧固定栏 */}
      {(variant === "desktop" || variant === "both") && (
        <nav
          className="h-full w-24 flex-col gap-0.5 border-r border-border bg-surface py-3 overflow-y-auto"
          role="tablist"
          aria-label="主导航"
        >
          <div className="flex flex-col gap-0.5">
            <p className="px-3 pb-1 pt-1 text-[10px] font-medium uppercase tracking-wider text-muted">
              视图
            </p>
            {NAV_ITEMS.filter((n) => !n.isWorkflow).map((item) => (
              <NavButton key={item.id} item={item} active={isActive(item)} onClick={() => handleClick(item)} />
            ))}
          </div>
          <div className="mt-2 flex flex-col gap-0.5">
            <p className="px-3 pb-1 pt-1 text-[10px] font-medium uppercase tracking-wider text-muted">
              工作流
            </p>
            {NAV_ITEMS.filter((n) => n.isWorkflow).map((item) => (
              <NavButton key={item.id} item={item} active={isActive(item)} onClick={() => handleClick(item)} />
            ))}
          </div>
        </nav>
      )}

      {/* 移动端：底部固定栏（图标 + 短标签横滚） */}
      {(variant === "mobile" || variant === "both") && (
        <nav
          className="fixed bottom-0 left-0 right-0 z-40 flex items-center gap-1 overflow-x-auto border-t border-border bg-surface/95 px-1 py-1.5 backdrop-blur-sm"
          role="tablist"
          aria-label="主导航"
        >
          {NAV_ITEMS.map((item) => {
            const active = isActive(item);
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => handleClick(item)}
                data-state={active ? "active" : undefined}
                className={`flex flex-1 min-w-0 flex-col items-center gap-0.5 rounded-md px-1 py-1.5 text-[10px] transition-colors duration-150 ${
                  active
                    ? "bg-accent/15 text-accent"
                    : "text-muted hover:bg-surface-2 hover:text-foreground"
                }`}
              >
                <span className="text-base leading-none" aria-hidden="true">{item.icon}</span>
                <span className="truncate font-medium">{item.label}</span>
              </button>
            );
          })}
        </nav>
      )}
    </>
  );
}

function NavButton({
  item,
  active,
  onClick,
}: {
  item: NavItem;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      data-state={active ? "active" : undefined}
      className={`flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-xs transition-colors duration-150 ${
        active
          ? "bg-accent/15 text-accent"
          : "text-muted hover:bg-surface-2 hover:text-foreground"
      }`}
    >
      <span className="text-base leading-none" aria-hidden="true">{item.icon}</span>
      <span className="font-medium">{item.label}</span>
    </button>
  );
}
