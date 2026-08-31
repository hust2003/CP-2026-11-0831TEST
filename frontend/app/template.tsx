"use client";

import { useEffect, useRef } from "react";

export default function PageTemplate({ children }: { children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.opacity = "0";
    el.style.transform = "translateY(6px)";
    // Force reflow so the browser registers the initial state before animating
    void el.offsetWidth;
    el.style.transition = "opacity 200ms ease-out, transform 200ms ease-out";
    el.style.opacity = "1";
    el.style.transform = "translateY(0)";
  }, [children]);

  return <div ref={ref}>{children}</div>;
}
