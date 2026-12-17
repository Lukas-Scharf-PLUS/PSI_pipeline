"""Tests for atmosphere_filter.py, the port of StaMPS step 8 (spatially correlated noise)."""

import numpy as np
import pytest

from snap_stamps.atmosphere_filter import estimate_scn, spatial_low_pass, temporal_high_pass, temporal_weights


def test_temporal_weights_rows_sum_to_one_and_skip_the_reference_date():
    weights = temporal_weights(np.arange(0, 120, 12.0), reference_index=3, time_window_days=365.0)
    np.testing.assert_allclose(weights.sum(axis=1), 1.0)
    assert (weights[:, 3] == 0).all()


def test_temporal_high_pass_removes_a_constant_and_keeps_fast_changes():
    days = np.arange(0, 3650, 12.0)  # ten years, so the 365-day window is short compared to the series
    rng = np.random.default_rng(0)
    constant = np.full((1, len(days)), 5.0)
    np.testing.assert_allclose(temporal_high_pass(constant, days, 0, 365.0), 0.0, atol=1e-12)
    noise = rng.normal(0, 1, (1, len(days)))
    high = temporal_high_pass(noise, days, 0, 365.0)
    assert np.corrcoef(high[0], noise[0])[0, 1] > 0.95


def test_spatial_low_pass_keeps_a_constant_and_smooths_a_spike():
    grid = np.arange(40) * 20.0
    xy = np.array([(x, y) for x in grid for y in grid])
    values = np.full((len(xy), 1), 3.0)
    np.testing.assert_allclose(spatial_low_pass(values, xy, sigma_m=100.0), 3.0)
    spike = np.zeros((len(xy), 1))
    centre = np.argmin(np.hypot(xy[:, 0] - 400, xy[:, 1] - 400))
    spike[centre] = 1.0
    smoothed = spatial_low_pass(spike, xy, sigma_m=100.0)
    # One of the ~80 points within 100 m: almost all of the spike is averaged away.
    assert smoothed[centre, 0] == pytest.approx(1 / (2 * np.pi * (100.0 / 20.0) ** 2), rel=0.1)


def test_estimate_scn_is_zero_on_the_reference_date():
    rng = np.random.default_rng(1)
    xy = rng.uniform(0, 1000, (200, 2))
    days = np.arange(0, 240, 12.0)
    scn = estimate_scn(rng.normal(0, 1, (200, len(days))), days, 4, xy, 100.0, 365.0)
    assert (scn[:, 4] == 0).all()


def test_estimate_scn_ignores_nan_like_stamps():
    xy = np.array([(x, 0.0) for x in range(0, 1000, 10)])
    days = np.arange(0, 120, 12.0)
    phase = np.ones((len(xy), len(days)))
    phase[0, 2] = np.nan
    assert np.isfinite(estimate_scn(phase, days, 0, xy, 100.0, 365.0)).all()


def test_estimate_scn_keeps_float32_and_does_not_change_its_input():
    rng = np.random.default_rng(2)
    xy = rng.uniform(0, 1000, (200, 2))
    days = np.arange(0, 240, 12.0)
    phase = rng.normal(0, 1, (200, len(days))).astype(np.float32)
    phase[0, 1] = np.nan
    scn = estimate_scn(phase, days, 4, xy, 100.0, 365.0)
    assert scn.dtype == np.float32
    assert np.isnan(phase[0, 1])  # the export's phase is not modified
    reference = estimate_scn(phase.astype(np.float64), days, 4, xy, 100.0, 365.0)
    np.testing.assert_allclose(scn, reference, atol=1e-4)
