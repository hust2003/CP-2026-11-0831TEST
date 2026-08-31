"""Tests for composer.zone_partition._default_n_jobs (SLURM-aware threads)."""

from __future__ import annotations

import os

from composer.zone_partition import _default_n_jobs

_SLURM_VARS = ("SLURM_CPUS_PER_TASK", "SLURM_NTASKS", "SLURM_CPUS_ON_NODE")


def _clear_slurm_env(monkeypatch) -> None:
    for var in _SLURM_VARS:
        monkeypatch.delenv(var, raising=False)


def test_default_n_jobs_reads_cpus_per_task(monkeypatch) -> None:
    monkeypatch.setenv("SLURM_CPUS_PER_TASK", "16")
    monkeypatch.setenv("SLURM_NTASKS", "8")
    assert _default_n_jobs() == 16


def test_default_n_jobs_prefers_cpus_per_task_over_ntasks(monkeypatch) -> None:
    monkeypatch.setenv("SLURM_CPUS_PER_TASK", "4")
    monkeypatch.setenv("SLURM_NTASKS", "32")
    assert _default_n_jobs() == 4


def test_default_n_jobs_falls_back_to_ntasks(monkeypatch) -> None:
    _clear_slurm_env(monkeypatch)
    monkeypatch.setenv("SLURM_NTASKS", "6")
    assert _default_n_jobs() == 6


def test_default_n_jobs_ignores_invalid_values(monkeypatch) -> None:
    _clear_slurm_env(monkeypatch)
    monkeypatch.setenv("SLURM_CPUS_PER_TASK", "abc")
    assert _default_n_jobs() == (os.cpu_count() or 1)


def test_default_n_jobs_fallback_to_cpu_count(monkeypatch) -> None:
    _clear_slurm_env(monkeypatch)
    assert _default_n_jobs() == (os.cpu_count() or 1)


def test_default_n_jobs_follows_affinity_without_slurm(monkeypatch) -> None:
    """Pinned process (taskset/container): use the affinity core count."""
    _clear_slurm_env(monkeypatch)
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: {0, 1, 2, 3})
    assert _default_n_jobs() == 4


def test_default_n_jobs_affinity_error_falls_back(monkeypatch) -> None:
    _clear_slurm_env(monkeypatch)

    def _raise(_pid: int) -> set[int]:
        raise OSError("no affinity info")

    monkeypatch.setattr(os, "sched_getaffinity", _raise)
    assert _default_n_jobs() == (os.cpu_count() or 1)
