"""Tests for ps_export.py with synthetic StaMPS results (no pystamps run needed)."""

import datetime
import math

import numpy as np
import pytest

from snap_stamps.ps_export import build_point_table, datenum_to_date, phase_to_mm, remove_plane

WAVELENGTH = 0.0555


def test_datenum_to_date():
    # MATLAB: datenum(2020,1,6) = 737796
    assert datenum_to_date(737796) == datetime.date(2020, 1, 6)


def test_phase_to_mm_sign_positive_towards_satellite():
    # Phase increase = longer range = away from the satellite = negative displacement.
    assert phase_to_mm(np.array([2 * math.pi]), WAVELENGTH)[0] == pytest.approx(-WAVELENGTH / 2 * 1000)


def test_remove_plane_removes_ramp_but_keeps_local_signal():
    rng = np.random.default_rng(0)
    xy = rng.uniform(0, 3000, size=(200, 2))
    local = np.where(np.arange(200) < 10, 1.0, 0.0)
    phase = (0.5 + 0.002 * xy[:, 0] - 0.001 * xy[:, 1] + local)[:, None]
    result = remove_plane(phase, xy)[:, 0]
    assert np.std(result[10:]) < 0.1
    # The fitted plane absorbs a little of the local signal (about 1 % here), as in StaMPS.
    assert result[:10].mean() - result[10:].mean() == pytest.approx(1.0, abs=0.03)


def test_build_point_table_gives_reference_zero_and_linear_velocity():
    rng = np.random.default_rng(1)
    n_ps = 50
    days = 737796 + np.arange(0, 6 * 10, 6)  # 10 dates, 6-day spacing
    master_ix = 5  # 1-based
    rate = np.where(np.arange(n_ps) == 0, -1e-3, 0.0)  # rad/day for PS 1, others stable
    ph_uw = rate[:, None] * (days - days[master_ix - 1])[None, :]
    results = {
        "n_ps": n_ps, "lonlat": np.column_stack((16.35 + rng.uniform(0, 0.01, n_ps), 48.2 + rng.uniform(0, 0.01, n_ps))),
        "xy": rng.uniform(0, 1000, (n_ps, 2)), "days": days.astype(float), "master_ix": master_ix,
        "ph_uw": ph_uw, "ph_scla": np.zeros_like(ph_uw), "mean_v": np.column_stack((np.zeros(n_ps), rate)),
        "coherence": np.ones(n_ps), "height": np.zeros(n_ps), "wavelength": WAVELENGTH,
        "parameters": {"ref_lon": [-math.inf, math.inf], "ref_lat": [-math.inf, math.inf], "ref_radius": math.inf},
    }
    table = build_point_table(results)
    reference_column = datenum_to_date(days[master_ix - 1]).strftime("%Y%m%d")
    assert (table[reference_column] == 0).all()
    # Phase decreasing in time = range getting shorter = moving towards the satellite = positive.
    expected = phase_to_mm(np.array([-1e-3]), WAVELENGTH)[0] * 365.25
    assert expected > 0
    assert table.loc[0, "velocity_mm_yr"] == pytest.approx(expected)
    # The plane/reference removal spreads a little of PS 1's signal over all PS.
    assert table.loc[0, "velocity_fit_mm_yr"] == pytest.approx(expected, rel=0.1)
