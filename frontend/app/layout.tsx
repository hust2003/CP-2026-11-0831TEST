import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";
import { TopBar } from "@/components/nav/TopBar";
import { TaskNav } from "@/components/nav/TaskNav";
import { ErrorBanner } from "@/components/nav/ErrorBanner";
import { MapCanvas } from "@/components/canvas/MapCanvas";
import { LoadingSkeleton } from "@/components/canvas/LoadingSkeleton";
import { DemoDataLoader } from "@/components/demo/DemoDataLoader";
import { LayoutChrome } from "./LayoutChrome";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

export const metadata: Metadata = {
  title: "ThermaNexus — 城镇供热源网荷储规划寻优",
  description: "基于分层递阶优化的城镇供热源网荷储自适应规划寻优平台",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="zh-CN" className={inter.variable} suppressHydrationWarning>
      <body className="min-h-screen bg-background text-foreground antialiased">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded focus:bg-accent focus:px-4 focus:py-2 focus:text-on-accent"
        >
          跳转到主内容
        </a>
        <Providers>
          <DemoDataLoader />
          <div className="flex h-screen flex-col">
            <TopBar />
            <div className="flex flex-1 overflow-hidden">
              {/* 桌面端侧栏（lg+ 可见） */}
              <div className="hidden lg:block">
                <TaskNav variant="desktop" />
              </div>
              <main id="main-content" className="relative flex-1">
                <MapCanvas />
                <div className="pointer-events-none absolute inset-0">
                  {/* 右侧面板：桌面 360px；移动端全宽 + 底部留白（底部栏高 ~56px） */}
                  <div className="pointer-events-auto absolute right-0 top-0 h-full w-full p-2 pb-20 lg:w-[360px] lg:p-3 lg:pb-2">
                    <LayoutChrome>{children}</LayoutChrome>
                  </div>
                </div>
              </main>
            </div>
          </div>
          {/* 移动端底部导航栏（lg 隐藏） */}
          <div className="lg:hidden">
            <TaskNav variant="mobile" />
          </div>
        </Providers>
      </body>
    </html>
  );
}
