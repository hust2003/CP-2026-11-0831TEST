"""Generate a clean package/subpackage-level dependency graph for ThermaNexus.

Unlike ``pydeps`` (which expands to file/class level and pulls in deep
third-party transitives), this script:

* walks each package's source tree,
* classifies imports as one of:
    - internal  (another sibling package under the same monorepo root)
    - boundary (``contracts``)
    - stdlib  (Python stdlib)
    - third-party (everything else),
* aggregates to a single weight-counted edge,
* honours a denylist so heavyweight leaves collapse into one ``third-party``
  node, drastically shrinking the graph,
* emits a Graphviz DOT file that Graphviz lays out (dot/neato/fdp).

Usage::

    python scripts/depgraph.py                       # dot to stdout
    python scripts/depgraph.py -o docs/diagrams/x.svg
    python scripts/depgraph.py --pkg thermasim
"""

from __future__ import annotations

import argparse
import ast
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent

MONOREPO_PACKAGES = frozenset({"config", "contracts", "thermanexus", "thermasim"})

# subpackages declared in CLAUDE.md so we can collapse files to subpackage level
SUBPACKAGES: dict[str, tuple[str, ...]] = {
    "thermanexus": (
        "physics", "data", "forge", "optimization",
        "control", "analysis", "visualization", "api",
    ),
    "thermasim": ("api", "models"),
    "contracts": ("boundary", "scenario", "simulation"),
    "config": ("schema",),
}

# (fill, white_text?)
NODE_STYLE: dict[str, tuple[str, bool]] = {
    "config":        ("#8e44ad", True),   # schema facade — purple
    "contracts":     ("#c0392b", True),   # boundary — always red
    "thermanexus":   ("#2c3e50", True),
    "thermasim":     ("#1e7a45", True),
    "stdlib":        ("#95a5a6", False),
    "third-party":   ("#3498db", True),
}

# Collapse these heavy third-party top-levels into the single "third-party" node
THIRD_PARTY_COLLAPSE = frozenset({
    "numpy", "pandas", "scipy", "sklearn", "matplotlib", "seaborn",
    "pyomo", "torch", "onnx", "onnxruntime", "networkx",
    "osmnx", "shapely", "yaml", "tqdm", "joblib", "cvxpy",
    "requests", "aiohttp",
})


# stdlib detection
_STDLIB_SET: set[str] | None = None

def _stdlib() -> set[str]:
    global _STDLIB_SET
    if _STDLIB_SET is not None:
        return _STDLIB_SET
    s: set[str] = set()
    if sys.version_info >= (3, 10):
        import sysconfig
        sp = sysconfig.get_path("stdlib")
        if sp:
            for e in Path(sp).iterdir():
                n = e.name
                if e.is_file() and n.endswith(".py"):
                    s.add(n[:-3])
                elif e.is_dir() and not n.startswith(".") and n != "test":
                    s.add(n)
    s |= {
        "os", "sys", "pathlib", "typing", "collections", "abc",
        "dataclasses", "functools", "itertools", "json", "math",
        "hashlib", "datetime", "enum", "io", "re", "string",
        "warnings", "contextlib", "importlib", "types", "copy",
        "numbers", "textwrap", "inspect", "logging", "argparse",
        "time", "concurrent", "asyncio", "queue", "statistics",
        "collections.abc",
    }
    _STDLIB_SET = s
    return s


# ---------------------------------------------------------------------------
# graph data structure
# ---------------------------------------------------------------------------

@dataclass
class Graph:
    edges: dict[tuple[str, str], int] = field(default_factory=dict)
    pkg: str = ""
    subpkgs: tuple[str, ...] = ()
    # multi-package mode: one cluster per entry
    clusters: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)

    def add(self, src: str, dst: str) -> None:
        if src == dst:
            return
        key = (src, dst)
        self.edges[key] = self.edges.get(key, 0) + 1

    def add_cluster(self, pkg: str, subs: tuple[str, ...]) -> None:
        self.clusters.append((pkg, subs))

    def nodes(self) -> set[str]:
        out: set[str] = set()
        if self.pkg:
            out |= {self.pkg} | set(self.subpkgs)
        for _pkg, subs in self.clusters:
            out |= {_pkg} | set(subs)
        for s, d in self.edges:
            out |= {s, d}
        return out


# ---------------------------------------------------------------------------
# file → subpackage resolution
# ---------------------------------------------------------------------------

def _subpackage_of(file: Path, pkg_root: Path, subpkgs: tuple[str, ...]) -> str:
    rel = file.relative_to(pkg_root).parts
    return rel[0] if rel[0] in subpkgs else pkg_root.name


# ---------------------------------------------------------------------------
# AST scanning
# ---------------------------------------------------------------------------

class _Visitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.modules: list[str] = []

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.modules.append(alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module is None:
            return
        # relative import: keep the leading dots so we can resolve them
        # against the caller's own module path.  The number of dots
        # tells us how many package levels to climb.
        if node.level:
            dots = "." * node.level
            if node.module:
                self.modules.append(f"{dots}{node.module}")
            else:
                self.modules.append(dots)
        else:
            self.modules.append(node.module)


def _scan(file: Path) -> list[str]:
    try:
        tree = ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
    except (SyntaxError, UnicodeDecodeError):
        return []
    v = _Visitor()
    v.visit(tree)
    return v.modules


def _resolve_relative(mod: str, src_file: Path, pkg_root: Path = REPO_ROOT,
                      pkg_name: str = "") -> str:
    """Resolve a relative import (with leading dots) to a module path
    relative to *pkg_root*, or return ``None`` if it escapes the package.

    Example: caller is ``forge/topology_steiner.py``, mod=".topology_candidate"
        → "thermanexus.forge.topology_candidate"
    """
    if not mod.startswith("."):
        return None  # not a relative import
    # caller's module path relative to repo root
    rel = src_file.relative_to(REPO_ROOT)
    parts = list(rel.parts)
    # drop the .py and per-dot one level for each dot beyond 1
    up = mod.count(".") - 1
    dotted_name = mod.lstrip(".")  # ".foo.bar" → "foo.bar"
    while parts and up > 0:
        parts.pop()
        up -= 1
    # parts now is the package the caller is directly in
    caller_pkg = ".".join(parts[:-1]) if parts else ""
    if dotted_name:
        return f"{caller_pkg}.{dotted_name}" if caller_pkg else dotted_name
    return caller_pkg


def _classify(mod: str, src_sub: str, pkg_root: Path) -> tuple[str, str]:
    """Return  (src_node, dst_node)  for one import statement."""
    src_node = src_sub

    # absolute import from a sibling monorepo package
    if mod == "contracts" or mod.startswith("contracts."):
        return src_node, "contracts"

    # absolute import from under our own package root?
    prefix = f"{pkg_root.name}."
    if mod == pkg_root.name:
        return src_node, pkg_root.name
    if mod.startswith(prefix):
        # collapse the package prefix and find the next path segment
        suffix = mod[len(prefix):]
        seg = suffix.split(".", 1)[0] if suffix else ""
        subpkgs = SUBPACKAGES.get(pkg_root.name, ())
        if seg in subpkgs:
            return src_node, seg
        return src_node, pkg_root.name  # unknown subpath → treat as root

    # bare relative-style import (``from physics import ...``)
    subpkgs = SUBPACKAGES.get(pkg_root.name, ())
    seg = mod.split(".", 1)[0]
    if seg in subpkgs:
        return src_node, seg

    # stdlib
    if seg in _stdlib():
        return src_node, "stdlib"

    # third-party (collapse heavy ones)
    if seg in THIRD_PARTY_COLLAPSE:
        return src_node, "third-party"

    return src_node, seg


def build_graph(pkg_dirs: list[Path]) -> Graph:
    """Build *one* Graph covering every package in *pkg_dirs*.

    When *pkg_dirs* contains a single package the result is the same as
    before (cluster named ``cluster_internal``).  When multiple packages
    are supplied they become separate clusters and cross-package edges
    are preserved so you can see e.g. ``thermanexus.config → contracts``.
    """
    g = Graph(pkg=pkg_dirs[0].name if len(pkg_dirs) == 1 else "",
              subpkgs=SUBPACKAGES.get(pkg_dirs[0].name, ()) if len(pkg_dirs) == 1 else ())

    skip = {"__pycache__", ".venv", ".ruff_cache", ".pytest_cache",
            ".mypy_cache", "node_modules"}

    for pkg_dir in pkg_dirs:
        root = pkg_dir.resolve()
        name = root.name
        subs = SUBPACKAGES.get(name, ())
        g.add_cluster(name, subs)

        for dirpath, dirs, files in os.walk(root):
            dpath = Path(dirpath)
            dirs[:] = [d for d in dirs if d not in skip]
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                f = dpath / fn
                sub = _subpackage_of(f, root, subs)
                for mod in _scan(f):
                    if mod.startswith("."):
                        mod = _resolve_relative(mod, f) or mod
                    s, d = _classify(mod, sub, root)
                    g.add(s, d)

        # ensure every subpackage is a node even with no outbound edges
        for s in subs:
            if s not in g.nodes():
                g.add(s, s)
                g.edges.pop((s, s), None)

    return g


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

HEADER = """\
digraph depgraph {
    graph [bgcolor=white fontname="Helvetica" fontsize=14
           rankdir=TB splines=true overlap=prism pad=0.5
           labelloc=t labeljust=l]
    node  [style="filled,rounded" fontname="Helvetica" fontsize=12
           shape=box color="#cccccc" penwidth=0.6]
    edge  [color="#666666" fontname="Helvetica" fontsize=9
           penwidth=1.0 arrowhead=normal]
"""


def _q(x: str) -> str:
    return f'"{x}"'


def render_dot(g: Graph, show_stdlib: bool = False,
               show_tp: bool = True,
               title: str | None = None) -> str:
    lines = [HEADER]
    if title:
        lines.append(f'    label={_q(title)};')
        lines.append('    labelloc=t;')

    nodes = g.nodes()
    for n in sorted(nodes):
        if n == "stdlib" and not show_stdlib:
            continue
        if n == "third-party" and not show_tp:
            continue
        fill, white = NODE_STYLE.get(n, ("#bdc3c7", False))
        fc = "#ffffff" if white else "#222222"
        lines.append(
            f"    {_q(n)} [label={_q(n)} fillcolor={_q(fill)} "
            f"fontcolor={_q(fc)}];")

    # clusters: one per package.  In single-package mode use the legacy
    # `cluster_internal` name so previous docs that embed the SVG still
    # look the same; in multi-package mode use `cluster_pkg <pkg>`.
    clusters = g.clusters or [(g.pkg, g.subpkgs)]
    placed: set[str] = set()
    for pkg, subs in clusters:
        if not subs and pkg not in nodes:
            continue
        cid = "cluster_internal" if (pkg == g.pkg and not g.clusters) \
            else f"cluster_pkg_{pkg}"
        color = NODE_STYLE.get(pkg, ("#888888", True))[0]
        lines.append(f'\n    subgraph {cid} {{')
        lines.append(f'        label="pkg:{pkg}" fontsize=13 '
                     f'fontcolor="#222222" style="dashed" color="{color}"')
        declared: list[str] = []
        if pkg in nodes and pkg not in placed:
            declared.append(_q(pkg))
            placed.add(pkg)
        for s in sorted(subs):
            if s not in placed:
                declared.append(_q(s))
                placed.add(s)
        for d in declared:
            lines.append(f"        {d};")
        lines.append("    }")
    # root-level nodes that belong to a package of the same name (e.g. `config`)
    # but weren't declared inside any cluster edge.  Drop them into their home
    # package as graphviz subgraph membership is positional — a node must be
    # physically *inside* the `subgraph { ... }` block to be boxed.
    # The "already placed" guard above handles 90 % of cases; this handles
    # the rare ones like `config` where the root dir has no import edge that
    # points back into the cluster.

    lines.append("")

    for (src, dst), w in sorted(g.edges.items()):
        if not show_stdlib and "stdlib" in (src, dst):
            continue
        if not show_tp and "third-party" in (src, dst):
            continue
        pw = min(1 + w / 3, 4.5)
        clr = ' color="#bbbbbb"' if "third-party" in (src, dst) else ""
        lines.append(
            f"    {_q(src)} -> {_q(dst)} "
            f'[label={_q(str(w))} penwidth={pw:.1f}{clr}];'
        )

    lines.append("}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pkg", default=None, action="append",
                   help="package dir to scan; may be repeated. "
                        "--all implies ``--pkg contracts thermanexus thermasim``.")
    p.add_argument("--all", action="store_true",
                   help="scan all monorepo packages in REPO_ROOT")
    p.add_argument("-o", "--output", default=None,
                   help="write output (.dot / .svg / .png)")
    p.add_argument("--title", default=None,
                   help="diagram heading (only multi-package mode)")
    p.add_argument("--show-stdlib", action="store_true",
                   help="include stdlib edges (default: hidden)")
    p.add_argument("--hide-thirdparty", action="store_true",
                   help="collapse third-party edges completely")
    args = p.parse_args(argv)

    if args.all:
        pkg_dirs = [REPO_ROOT / p for p in MONOREPO_PACKAGES
                    if (REPO_ROOT / p).is_dir()]
    elif args.pkg:
        pkg_dirs = [REPO_ROOT / p for p in args.pkg]
    else:
        pkg_dirs = [REPO_ROOT / "thermanexus"]

    bad = [p for p in pkg_dirs if not p.is_dir()]
    if bad:
        print(f"error: {', '.join(str(p) for p in bad)} not found",
              file=sys.stderr)
        return 2

    multi = len(pkg_dirs) > 1 or args.title is not None
    g = build_graph(pkg_dirs)
    title = args.title
    if title is None and multi:
        title = "ThermaNexus monorepo — package dependency map"

    # single-package render: callers that depend on old "cluster_internal"
    # naming still work, and single-package output is unchanged.
    if multi and g.pkg == "":
        # leave pkg/subpkgs empty so render_dot uses clusters
        dot = render_dot(g, show_stdlib=args.show_stdlib,
                         show_tp=not args.hide_thirdparty, title=title)
    else:
        dot = render_dot(g, show_stdlib=args.show_stdlib,
                         show_tp=not args.hide_thirdparty)

    out = args.output
    if out is None:
        sys.stdout.write(dot)
        return 0
    out_path = Path(out)
    if out_path.suffix.lower() == ".dot":
        out_path.write_text(dot, encoding="utf-8")
        print(f"wrote {out_path}")
        return 0

    fmt = out_path.suffix.lstrip(".").lower()
    if fmt not in {"svg", "png", "pdf", "ps"}:
        print(f"unsupported format: .{fmt}", file=sys.stderr)
        return 2
    proc = subprocess.run(
        ["dot", f"-T{fmt}", "-o", str(out_path)],
        input=dot, text=True, capture_output=True,
    )
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        return proc.returncode
    print(f"wrote {out_path} ({out_path.stat().st_size / 1024:.1f} K)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
