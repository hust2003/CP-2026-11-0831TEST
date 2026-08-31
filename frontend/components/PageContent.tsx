/**
 * 页面内容容器——统一的滚动内容区（含标题）。
 * 所有页面主内容使用此组件包裹，保证一致的边距、背景和滚动行为。
 */
export function PageContent({
  title,
  children,
  className,
}: {
  title?: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={`flex-1 overflow-y-auto rounded-lg border border-border bg-surface/60 p-4 ${className ?? ""}`}>
      {title && <h2 className="mb-4 text-lg font-semibold text-foreground">{title}</h2>}
      {children}
    </div>
  );
}
