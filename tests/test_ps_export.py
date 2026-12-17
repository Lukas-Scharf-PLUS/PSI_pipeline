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


MEAN_RANGE_M = 842_454.0
MEAN_INCIDENCE_RAD = math.radians(35.0)
HEADING_DEG = 349.8  # ascending track 73: looks towards 79.8° (ENE)


def synthetic_results(ph_uw, days, master_ix, xy, k_ps_uw=None, rate=None):
    """pystamps-like results for ``build_point_table`` (one row per PS)."""
    n_ps = ph_uw.shape[0]
    rng = np.random.default_rng(1)
    return {
        "n_ps": n_ps, "lonlat": np.column_stack((16.35 + xy[:, 0] / 74_000, 48.2 + xy[:, 1] / 111_000)),
        "xy": xy, "days": days.astype(float), "master_ix": master_ix,
        "phase": ph_uw,  # unwrapped phase minus the DEM-error phase (zero here)
        "mean_v": np.column_stack((np.zeros(n_ps), np.zeros(n_ps) if rate is None else rate)),
        "coherence": np.ones(n_ps), "height": rng.uniform(200, 230, n_ps), "wavelength": WAVELENGTH,
        "k_ps_uw": np.zeros(n_ps) if k_ps_uw is None else k_ps_uw,
        "mean_range": MEAN_RANGE_M, "mean_incidence": MEAN_INCIDENCE_RAD, "heading": HEADING_DEG,
        "parameters": {"ref_lon": [-math.inf, math.inf], "ref_lat": [-math.inf, math.inf], "ref_radius": math.inf,
                       "scn_wavelength": 100.0, "scn_time_win": 365.0},
    }


def test_build_point_table_gives_reference_zero_and_linear_velocity():
    rng = np.random.default_rng(1)
    n_ps = 50
    days = 737796 + np.arange(0, 6 * 10, 6)  # 10 dates, 6-day spacing
    master_ix = 5  # 1-based
    rate = np.where(np.arange(n_ps) == 0, -1e-3, 0.0)  # rad/day for PS 1, others stable
    ph_uw = rate[:, None] * (days - days[master_ix - 1])[None, :]
    results = synthetic_results(ph_uw, days, master_ix, rng.uniform(0, 1000, (n_ps, 2)), rate=rate)
    # Without the atmosphere filter: it would smooth PS 1's lone signal with its neighbours.
    table = build_point_table(results, atmosphere_filter=False)
    assert "atmosphere_rms_mm" not in table
    # No DEM error: the scatterer is where SNAP put the pixel.
    np.testing.assert_allclose(table["lon"], table["lon_dem"])
    np.testing.assert_allclose(table["height_m"], table["height_dem_m"])
    reference_column = datenum_to_date(days[master_ix - 1]).strftime("%Y%m%d")
    assert (table[reference_column] == 0).all()
    # Phase decreasing in time = range getting shorter = moving towards the satellite = positive.
    expected = phase_to_mm(np.array([-1e-3]), WAVELENGTH)[0] * 365.25
    assert expected > 0
    assert table.loc[0, "velocity_mm_yr"] == pytest.approx(expected)
    # The plane/reference removal spreads a little of PS 1's signal over all PS.
    assert table.loc[0, "velocity_fit_mm_yr"] == pytest.approx(expected, rel=0.1)


def test_build_point_table_moves_a_point_above_the_dem_away_from_the_satellite():
    n_ps, days, master_ix = 20, 737796 + np.arange(0, 60, 6), 1
    xy = np.column_stack((np.arange(n_ps) * 50.0, np.zeros(n_ps)))
    # Look-angle error that means 10 m above the DEM for PS 1 (see ps_geolocation.py).
    ten_metres = -10.0 * 4 * math.pi / (WAVELENGTH * MEAN_RANGE_M * math.sin(MEAN_INCIDENCE_RAD))
    k_ps_uw = np.where(np.arange(n_ps) == 0, ten_metres, 0.0)
    results = synthetic_results(np.zeros((n_ps, len(days))), days, master_ix, xy, k_ps_uw=k_ps_uw)
    table = build_point_table(results, atmosphere_filter=False)
    assert table.loc[0, "dem_error_m"] == pytest.approx(10.0)
    assert table.loc[0, "height_m"] == pytest.approx(table.loc[0, "height_dem_m"] + 10.0)
    # Look direction 79.8°: east and a little north, 10 m / tan(35°) = 14.3 m.
    assert table.loc[0, "lon"] > table.loc[0, "lon_dem"]
    assert table.loc[0, "lat"] > table.loc[0, "lat_dem"]
    np.testing.assert_allclose(table.loc[1:, "lon"], table.loc[1:, "lon_dem"])


def test_build_point_table_atmosphere_filter_removes_smooth_random_noise():
    rng = np.random.default_rng(2)
    grid = np.arange(30) * 50.0  # 30 x 30 PS, 50 m apart
    xy = np.array([(x, y) for x in grid for y in grid])
    days = 737796 + np.arange(0, 730, 12)  # two years, 12-day spacing
    master_ix = 30
    # Atmosphere: a 400 m wide bump in the middle with a random strength per date (0 on the reference date).
    bump = np.exp(-((xy[:, 0] - 725) ** 2 + (xy[:, 1] - 725) ** 2) / (2 * 400.0**2))
    strength = rng.normal(0, 2.0, len(days))
    strength[master_ix - 1] = 0.0
    ph_uw = bump[:, None] * strength[None, :]
    results = synthetic_results(ph_uw, days, master_ix, xy)

    unfiltered = build_point_table(results, atmosphere_filter=False)
    filtered = build_point_table(results, atmosphere_filter=True)
    date_columns = [name for name in filtered.columns if name.isdigit()]
    rms_before = np.sqrt(np.mean(unfiltered[date_columns].to_numpy() ** 2))
    rms_after = np.sqrt(np.mean(filtered[date_columns].to_numpy() ** 2))
    # There is no deformation, so all of it is noise. About 15 % stays, by design (as in
    # StaMPS): the 365-day low-pass in time keeps ~1/sqrt(dates in the window) of random
    # noise as 'slow' signal, and the 100 m Gaussian flattens the bump by ~6 %.
    assert rms_after < 0.25 * rms_before
    assert (filtered["atmosphere_rms_mm"] > 0).all()
    reference_column = datenum_to_date(days[master_ix - 1]).strftime("%Y%m%d")
    assert (filtered[reference_column] == 0).all()


def test_load_results_needs_the_parts_of_the_stamps_step(tmp_path):
    from types import SimpleNamespace

    from snap_stamps.ps_export import load_results

    config = SimpleNamespace(stamps_dir=tmp_path, pystamps=SimpleNamespace(merge_parts=2))
    with pytest.raises(FileNotFoundError):
        load_results(config)
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts" / "parts.json").write_text('[{"name": "part_1", "patches": [], "range": [1, 2]}]')
    with pytest.raises(ValueError):  # 1 part on disk, 2 in the config
        load_results(config)
