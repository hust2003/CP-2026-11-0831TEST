"use client";

import { ThemeProvider } from "next-themes";
import type { ReactNode } from "react";

/**
 * Client providers. next-themes toggles a `.dark` class on <html>; our semantic
 * design tokens in globals.css respond to it. defaultTheme="light" so the first
 * paint is the light (rice-paper) theme.
 */
export function Providers({ children }: { children: ReactNode }) {
  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="light"
      enableSystem={false}
      disableTransitionOnChange
    >
      {children}
    </ThemeProvider>
  );
}
