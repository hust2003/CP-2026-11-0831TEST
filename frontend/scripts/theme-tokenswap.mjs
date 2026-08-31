// Semantic theme token swap.
// Replaces raw dark-mode Tailwind `slate-*`/`zinc-*`/amber luminance classes
// with semantic theme tokens (bg-surface, text-muted, ...) so the UI flips
// between light (:root, default) and dark (.dark) via next-themes.
//
// Usage:
//   node scripts/theme-tokenswap.mjs            # dry-run, prints a summary
//   node scripts/theme-tokenswap.mjs --apply    # writes changes
//
// The mapping is by visual ROLE, so it reads correctly in BOTH themes.

import { readFileSync, writeFileSync, statSync } from "node:fs";
import { globSync } from "node:fs";
import { relative } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const APPLY = process.argv.includes("--apply");

// Ordered: more-specific tokens (opacity suffixes, from-/to- gradients) first
// so they aren't swallowed by a more general rule applied before them.
const RULES = [
  // --- gradients (keep direction, swap stops to semantic) ---
  [/\bfrom-slate-900\b/g, "from-surface"],
  [/\bto-slate-950\b/g, "to-background"],

  // --- background: opacity variants of slate-900 (keep the /60, /80) ---
  [/\bbg-slate-900\/80\b/g, "bg-surface/80"],
  [/\bbg-slate-900\/60\b/g, "bg-surface/60"],
  [/\bbg-slate-900\/50\b/g, "bg-surface/50"],
  [/\bbg-amber-500\/15\b/g, "bg-accent/15"],

  // --- background: page ---
  [/\bbg-slate-950\b/g, "bg-background"],
  [/\bbg-zinc-950\b/g, "bg-background"],

  // --- background: card / surface ---
  [/\bbg-slate-900\b/g, "bg-surface"],
  [/\bbg-zinc-900\b/g, "bg-surface"],

  // --- background: raised inner element ---
  [/\bbg-slate-800\b/g, "bg-surface-2"],
  [/\bbg-zinc-800\b/g, "bg-surface-2"],

  // --- background: hover / active raised state ---
  [/\bbg-slate-700\b/g, "bg-surface-hover"],
  [/\bbg-slate-600\b/g, "bg-surface-hover"],

  // --- amber accent (surface tint + filled) ---
  [/\bbg-amber-950\b/g, "bg-accent-soft"],
  [/\bbg-amber-600\b/g, "bg-accent"],
  [/\bbg-amber-500\b/g, "bg-accent"],

  // --- text: primary (headings + body) ---
  [/\btext-slate-100\b/g, "text-foreground"],
  [/\btext-slate-200\b/g, "text-foreground"],
  [/\btext-zinc-200\b/g, "text-foreground"],
  [/\btext-zinc-300\b/g, "text-foreground"],
  [/\btext-slate-50\b/g, "text-foreground"],

  // --- text: muted / secondary ---
  [/\btext-slate-300\b/g, "text-muted"],
  [/\btext-slate-400\b/g, "text-muted"],
  [/\btext-slate-500\b/g, "text-muted"],
  [/\btext-slate-600\b/g, "text-muted"],
  [/\btext-zinc-400\b/g, "text-muted"],
  [/\btext-zinc-500\b/g, "text-muted"],
  [/\btext-zinc-600\b/g, "text-muted"],

  // --- text: accent ---
  [/\btext-amber-300\b/g, "text-accent"],
  [/\btext-amber-400\b/g, "text-accent"],
  [/\btext-amber-500\b/g, "text-accent"],

  // --- border: standard ---
  [/\bborder-slate-800\b/g, "border-border"],
  [/\bborder-zinc-800\b/g, "border-border"],

  // --- border: stronger / hover ---
  [/\bborder-slate-700\b/g, "border-border-strong"],
  [/\bborder-slate-600\b/g, "border-border-strong"],
  [/\bborder-zinc-700\b/g, "border-border-strong"],
  [/\bborder-zinc-500\b/g, "border-border-strong"],

  // --- border: accent ---
  [/\bborder-amber-800\b/g, "border-accent"],
  [/\bborder-amber-500\b/g, "border-accent"],
];

// The gray family is sparse and semantically ambiguous (e.g. gray-100 was a
// *light* bg used inside the dark theme). Hand-tune those in a second pass.
const GRAY_RULES = [
  [/\bbg-gray-100\b/g, "bg-surface-2"],
  [/\bborder-gray-100\b/g, "border-border"],
  [/\btext-gray-400\b/g, "text-muted"],
  [/\btext-gray-500\b/g, "text-muted"],
  [/\btext-gray-600\b/g, "text-muted"],
  [/\bfill-gray-700\b/g, "fill-foreground"],
  [/\bfill-gray-500\b/g, "fill-muted"],
];

function runOn(content, rules) {
  let out = content;
  const hits = {};
  for (const [re, rep] of rules) {
    let m;
    const count = (out.match(re) || []).length;
    if (count) hits[`${re.source} → ${rep}`] = count;
    out = out.replace(re, rep);
  }
  return { out, hits };
}

const files = globSync("**/*.{tsx,ts}", {
  cwd: root,
  ignore: [
    "node_modules/**",
    ".next/**",
    "scripts/**",
    "**/*.d.ts",
  ],
  absolute: true,
}).filter((p) => {
  try {
    return statSync(p).isFile();
  } catch {
    return false;
  }
});

let totalFiles = 0;
const allHits = {};

for (const abs of files) {
  const before = readFileSync(abs, "utf8");
  const { out: mid, hits: h1 } = runOn(before, RULES);
  const { out, hits: h2 } = runOn(mid, GRAY_RULES);
  const merged = { ...h1, ...h2 };
  const changed = Object.keys(merged).length > 0;
  if (!changed) continue;
  totalFiles++;
  for (const [k, v] of Object.entries(merged)) {
    allHits[k] = (allHits[k] || 0) + v;
  }
  if (APPLY) writeFileSync(abs, out, "utf8");
  const tag = APPLY ? "APPLIED" : "dry-run";
  console.log(`[${tag}] ${relative(root, abs)}`);
  for (const [k, v] of Object.entries(merged)) {
    console.log(`        ${v}×  ${k}`);
  }
}

console.log("\n=== SUMMARY ===");
console.log(`Mode:            ${APPLY ? "APPLIED" : "dry-run (no files written)"}`);
console.log(`Files touched:   ${totalFiles}`);
console.log(`Replacements:`);
for (const [k, v] of Object.entries(allHits).sort((a, b) => b[1] - a[1])) {
  console.log(`   ${String(v).padStart(5)}×  ${k}`);
}
if (!APPLY) {
  console.log("\nRun with --apply to write changes.");
}
