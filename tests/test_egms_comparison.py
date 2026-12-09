"""Tests for egms_comparison.py: alignment and metrics on synthetic points."""

import numpy as np
import pandas as pd
import pytest
import shapely

from snap_stamps.egms_comparison import Grid, compare_velocities, nmad


def test_nmad_of_normal_values_is_close_to_std():
    values = np.random.default_rng(0).normal(0, 2, 20000)
    assert nmad(values) == pytest.approx(2, rel=0.05)


def test_offset_between_datasets_is_removed_by_alignment():
    rng = np.random.default_rng(2)
    x, y = rng.uniform(0, 1000, 4000), rng.uniform(0, 1000, 4000)
    velocity = np.where(x < 200, -5.0, 0.0)  # one subsiding strip, the rest stable
    egms = pd.DataFrame({"x": x, "y": y, "velocity": velocity})
    ours = pd.DataFrame({"x": x + 1, "y": y + 1, "velocity": velocity + 3.0})  # other reference point
    grid = Grid(shapely.box(0, 0, 1000, 1000), 40)
    result, aligned = compare_velocities(ours, egms, grid, tolerance=1.0, stable_min_points=2)
    assert result["offsets_mm_yr"]["ours"] - result["offsets_mm_yr"]["egms"] == pytest.approx(3.0, abs=0.01)
    assert result["aligned"]["RMSE"] < 0.5
    assert result["raw"]["bias"] == pytest.approx(3.0, abs=0.3)
