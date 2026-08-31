"""Tests for district decomposition (Beijing-scale expansion)."""

import pytest

from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.district import (
    DistrictDecompositionResult,
    DistrictSubproblemResult,
    build_district_model,
    solve_district_decomposition,
    solve_district_rolling,
)
from thermanexus.optimization.investment import (
    build_investment_model,
    solve_investment,
)
from thermanexus.optimization.solver import (
    extract_dispatch,
    invested_pipe_diameters_mm,
)


def _get_investment_results(config, model_input):
    """Helper: solve investment LP and extract results."""
    inv_model = build_investment_model(config, model_input)
    inv_result = solve_investment(config, model_input, return_model=True)
    # solve_investment returns (result, model) when return_model=True
    if isinstance(inv_result, tuple):
        inv_result, inv_model = inv_result
    assert inv_result.status == "optimal", f"Investment failed: {inv_result.status}"
    disp = extract_dispatch(inv_model)
    pipe_diams = invested_pipe_diameters_mm(inv_model)
    return disp.capacities, pipe_diams


def test_district_model_builds():
    """Test that build_district_model creates a valid model for one district."""
    result = run_scenario_pipeline("virtual-small-001")
    config, mi = result.config, result.model_input
    capacities, pipe_diams = _get_investment_results(config, mi)

    # Get first district
    district_id = config.spatial.zones[0].id

    # Build district model
    model = build_district_model(
        config, mi, district_id, capacities, pipe_diams
    )
    assert model is not None
    # Model should have key variables
    assert hasattr(model, "x_out")
    assert hasattr(model, "demand")


def test_district_decomposition_runs():
    """Test that solve_district_decomposition runs end-to-end."""
    result = run_scenario_pipeline("virtual-small-001")
    config, mi = result.config, result.model_input
    capacities, pipe_diams = _get_investment_results(config, mi)

    # Run district decomposition
    dresult = solve_district_decomposition(
        config, mi, capacities, pipe_diams, max_iter=3, verbose=False
    )
    assert isinstance(dresult, DistrictDecompositionResult)
    assert dresult.status in {"optimal", "max_iter"}
    assert len(dresult.district_results) == len(config.spatial.zones)


def test_district_vs_monolithic():
    """Test that district decomposition gives similar objective to monolithic."""
    result = run_scenario_pipeline("virtual-small-001")
    config, mi = result.config, result.model_input
    capacities, pipe_diams = _get_investment_results(config, mi)

    # Monolithic operation LP
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    mono_model = build_operation_model(config, mi, capacities, pipe_diams)
    mono_result = solve(mono_model, objective="cost")
    assert mono_result.status == "optimal"

    # District decomposition
    dresult = solve_district_decomposition(
        config, mi, capacities, pipe_diams, max_iter=20, verbose=False
    )

    # Objectives should be within 1%
    if dresult.status == "optimal" and mono_result.status == "optimal":
        rel_diff = abs(dresult.objective - mono_result.objective) / max(
            abs(mono_result.objective), 1e-10
        )
        assert rel_diff < 0.01, f"Objective difference: {rel_diff:.4f}"


def test_rolling_district_runs():
    """Test that rolling district decomposition runs end-to-end."""
    result = run_scenario_pipeline("virtual-small-001")
    config, mi = result.config, result.model_input
    capacities, pipe_diams = _get_investment_results(config, mi)

    # Run rolling district decomposition (48h windows)
    dresult = solve_district_rolling(
        config, mi, capacities, pipe_diams,
        window_size=48, max_iter_first=5, max_iter_warm=3, verbose=False,
    )
    assert isinstance(dresult, DistrictDecompositionResult)
    assert dresult.status in {"optimal", "max_iter"}
    assert len(dresult.district_results) == len(config.spatial.zones)
