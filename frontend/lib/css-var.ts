/**
 * Read a CSS custom property off <html> at runtime.
 *
 * Canvas 2D / Cytoscape / hand-rolled SVG can't consume `var(--x)` directly,
 * so components call this to resolve a semantic token to a concrete color that
 * tracks the active theme (light ↔ dark via next-themes).
 *
 * @example
 *   ctx.fillStyle = cssVar("--muted");
 */
export function cssVar(name: string, fallback = "#888"): string {
  if (typeof window === "undefined") return fallback;
  const v = getComputedStyle(document.documentElement)
    .getPropertyValue(name)
    .trim();
  return v || fallback;
}
