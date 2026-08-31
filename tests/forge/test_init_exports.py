"""验证 forge/__init__.py 导出所有公开 API 符号及 R11 规则。"""

import ast
from pathlib import Path

import pytest

EXPECTED_EXPORTS = {
    # topology_candidate
    "CandEdge",
    "generate_candidate_pipes",
    # topology_steiner
    "select_topology_steiner",
    # siting_source
    "HeatSourceCandidate",
    "SelectedSite",
    "select_heat_source_sites",
    # siting_substation
    "BuildingCluster",
    "RootCandidate",
    "suggest_substation_location",
    # siting_storage
    "StorageFeasibilityReport",
    "check_storage_feasibility",
    # clustering
    "ZonePartitioningSuggestion",
    "suggest_zone_partitioning",
    "density_coefficient",
    # classification
    "ParadigmLabel",
    "classify_zone",
    "classify_all_zones",
    # pipe_sizing
    "enumerate_pipe_diameters",
    # diagnostics
    "HomogeneityReport",
    "AggregationAuditReport",
    "LeidenReport",
    "audit_homogeneity",
    "audit_aggregation_error",
    "cross_validate_leiden",
}


def test_all_expected_exports_present():
    """Every symbol in EXPECTED_EXPORTS must be importable from thermanexus.forge."""
    import thermanexus.forge as forge

    missing = []
    for name in sorted(EXPECTED_EXPORTS):
        if not hasattr(forge, name):
            missing.append(name)

    if missing:
        pytest.fail(f"Missing exports from thermanexus.forge: {missing}")


def _inside_type_checking(node: ast.AST) -> bool:
    """Check if *node* is inside an ``if TYPE_CHECKING:`` block."""
    parent = getattr(node, "_parent", None)
    while parent is not None:
        if (
            isinstance(parent, ast.If)
            and isinstance(parent.test, ast.Name)
            and parent.test.id == "TYPE_CHECKING"
        ):
            return True
        parent = getattr(parent, "_parent", None)
    return False


def test_no_optimization_import_in_forge():
    """Verify forge/ never imports from optimization/ at runtime (R11 enforcement).

    TYPE_CHECKING imports are allowed — they are stripped at runtime and used
    only for static analysis.
    """
    forge_dir = Path(__file__).parent.parent.parent / "thermanexus" / "forge"
    violations = []

    for py_file in sorted(forge_dir.glob("*.py")):
        if py_file.name.startswith("_"):
            continue
        source = py_file.read_text()
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue

        # Attach parent references for TYPE_CHECKING detection
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                child._parent = node  # type: ignore[attr-defined]

        for node in ast.walk(tree):
            if _inside_type_checking(node):
                continue
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "optimization" in alias.name:
                        violations.append(f"{py_file.name}: imports {alias.name}")

            elif (
                isinstance(node, ast.ImportFrom)
                and node.module
                and "optimization" in node.module
            ):
                violations.append(
                    f"{py_file.name}: from {node.module} import ..."
                )

    if violations:
        pytest.fail(
            "R11 violation — forge/ imports optimization/:\n"
            + "\n".join(violations)
        )
