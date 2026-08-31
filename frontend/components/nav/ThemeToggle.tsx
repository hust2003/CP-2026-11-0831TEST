"use client";

import { useEffect, useState } from "react";
import { useTheme } from "next-themes";

/**
 * Light/dark toggle. next-themes drives the `.dark` class on <html>; our
 * semantic tokens in globals.css flip to match. Default is light (see
 * providers.tsx — defaultTheme="light").
 */
export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  // Avoid SSR/CSR content mismatch: render a stable placeholder until mounted
  useEffect(() => setMounted(true), []);

  const isDark = resolvedTheme === "dark";

  return (
    <button
      type="button"
      aria-label={isDark ? "切换到浅色主题" : "切换到深色主题"}
      title={isDark ? "切换到浅色主题" : "切换到深色主题"}
      onClick={() => setTheme(isDark ? "light" : "dark")}
      className="relative flex h-8 w-14 items-center rounded-full border border-border bg-surface-2 px-1 transition-colors duration-200 hover:border-border-strong"
    >
      <span
        className={`flex h-6 w-6 items-center justify-center rounded-full bg-accent text-surface text-sm transition-transform duration-200 ${
          (mounted && isDark) ? "translate-x-6" : "translate-x-0"
        }`}
      >
        {mounted ? (isDark ? "🌙" : "☀️") : "☀️"}
      </span>
    </button>
  );
}
