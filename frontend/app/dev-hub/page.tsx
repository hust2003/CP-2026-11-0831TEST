import Link from "next/link";

const MODULES = [
  {
    href: "/scenario",
    label: "场景管理",
    summary: "创建、编辑供热规划场景。支持预设模板、JSON 导入与表单编辑。",
    stat: "场景配置",
    accent: "border-l-amber-500",
  },
  {
    href: "/optimize",
    label: "优化计算",
    summary: "一键触发投资与运行双层优化。实时进度显示，Pareto 前沿计算。",
    stat: "双层 LP",
    accent: "border-l-emerald-500",
  },
  {
    href: "/dashboard",
    label: "结果仪表盘",
    summary: "9 张交互图表：装机容量、调度出力、成本、排放、储热、能流等。",
    stat: "9 图表",
    accent: "border-l-sky-500",
  },
  {
    href: "/compose",
    label: "Compose 总览",
    summary: "composer 产出的城市 zone 分区统计、Voronoi 图、KPI 与典型年气象。",
    stat: "zone 分区",
    accent: "border-l-amber-500",
  },
  {
    href: "/mpc",
    label: "MPC 演示",
    summary: "模型预测控制闭环仿真。48h 滚动窗口，LP/NN 双模式，步进回放。",
    stat: "实时仿真",
    accent: "border-l-violet-500",
  },
  {
    href: "/sensitivity",
    label: "敏感性分析",
    summary: "对贴现率、碳价、燃料价格等参数做一维敏感性扫描，观察成本与排放变化。",
    stat: "参数扫描",
    accent: "border-l-orange-500",
  },
  {
    href: "/compare",
    label: "多方案对比",
    summary: "大网 / 分区 / 分布式三条改造路线的成本、排放、利旧分对比与 Pareto 前沿。",
    stat: "3 路线",
    accent: "border-l-rose-500",
  },
];

export default function HomePage() {
  return (
    <div className="space-y-8">
      {/* Hero */}
      <section className="rounded-xl border border-border bg-gradient-to-br from-surface to-background p-8">
        <div className="max-w-2xl">
          <h2 className="text-2xl font-bold tracking-tight text-foreground">
            温故知新，筹策可施
          </h2>
          <p className="mt-3 leading-relaxed text-muted">
            基于分层递阶优化的城镇供热源网荷储自适应规划寻优平台。
            两阶段优化框架在存量管网约束下实现低碳重构与
            闭环验证，为数字化供热规划提供编制工具。
          </p>
        </div>

        {/* Key metrics */}
        <div className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
          {[
            ["求解规模", "~250K 变量"],
            ["求解耗时", "30–120 s"],
            ["约束类型", "13 共享工厂"],
            ["MPC 周期", "1h / 48h 窗口"],
          ].map(([label, value]) => (
            <div
              key={label}
              className="rounded-lg border border-border bg-surface/50 px-4 py-3"
            >
              <dt className="text-xs text-muted">{label}</dt>
              <dd className="mt-1 font-mono text-sm font-semibold text-foreground">
                {value}
              </dd>
            </div>
          ))}
        </div>
      </section>

      {/* Module cards */}
      <section>
        <h3 className="mb-4 text-sm font-semibold uppercase tracking-wider text-muted">
          功能模块
        </h3>
        <div className="grid gap-4 sm:grid-cols-2">
          {MODULES.map((mod) => (
            <Link
              key={mod.href}
              href={mod.href}
              className={`group rounded-lg border border-border bg-surface/60 border-l-2 ${mod.accent} p-5 transition-colors hover:bg-surface hover:border-border-strong`}
            >
              <div className="flex items-center justify-between">
                <h4 className="font-semibold text-foreground group-hover:text-foreground">
                  {mod.label}
                </h4>
                <span className="rounded bg-surface-2 px-2 py-0.5 font-mono text-[10px] text-muted">
                  {mod.stat}
                </span>
              </div>
              <p className="mt-2 text-sm leading-relaxed text-muted">
                {mod.summary}
              </p>
            </Link>
          ))}
        </div>
      </section>

      {/* Footer note */}
      <p className="text-center text-xs text-muted">
        温故知新，筹策可施 · ThermaNexus v0.1 · Challenge Cup 2026 · CABR 揭榜挂帅
      </p>
    </div>
  );
}
