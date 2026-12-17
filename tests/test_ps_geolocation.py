"""Tests for ps_geolocation.py: height from the DEM error and the corrected position."""

import math

import numpy as np
import pytest

from snap_stamps.ps_geolocation import (corrected_lonlat, dem_error_m, horizontal_shift_m, look_angle_error,
                                         viewing_geometry)

WAVELENGTH = 0.05546576


def test_viewing_geometry_looks_right_of_the_heading():
    assert viewing_geometry(842_000.0, 0.61, 349.8).look_azimuth_deg == pytest.approx(79.8)
    assert viewing_geometry(842_000.0, 0.61, 190.0).look_azimuth_deg == pytest.approx(280.0)  # descending


@pytest.mark.parametrize(("mean_range", "mean_incidence"), [(0.0, 0.6), (842_000.0, 0.0), (842_000.0, 2.0)])
def test_viewing_geometry_rejects_missing_values(mean_range, mean_incidence):
    with pytest.raises(ValueError, match="viewing geometry"):
        viewing_geometry(mean_range, mean_incidence, 349.8)


def test_dem_error_sign_and_scale():
    geometry = viewing_geometry(842_000.0, math.radians(35.0), 349.8)
    metres_per_unit = WAVELENGTH * 842_000.0 * math.sin(math.radians(35.0)) / (4 * math.pi)
    # Negative K_ps_uw = above the DEM (sign checked against the BEV DSM, see the module).
    assert dem_error_m(np.array([-10.0 / metres_per_unit]), WAVELENGTH, geometry)[0] == pytest.approx(10.0)


def test_look_angle_error_is_the_inverse_of_dem_error():
    geometry = viewing_geometry(842_000.0, math.radians(35.0), 349.8)
    heights = np.array([-3.0, 0.0, 12.5])
    np.testing.assert_allclose(dem_error_m(look_angle_error(heights, WAVELENGTH, geometry), WAVELENGTH, geometry),
                               heights)


def test_corrected_lonlat_moves_along_the_look_direction():
    from pyproj import Geod

    geometry = viewing_geometry(842_000.0, math.radians(45.0), 0.0)  # looks east
    lon, lat = corrected_lonlat([16.36, 16.36], [48.2, 48.2], [10.0, -10.0], geometry)
    azimuth, _, distance = Geod(ellps="WGS84").inv([16.36, 16.36], [48.2, 48.2], lon, lat)
    np.testing.assert_allclose(distance, 10.0, atol=1e-6)  # tan(45°) = 1
    assert azimuth[0] == pytest.approx(90.0, abs=1e-6)   # above the DEM: away from the satellite
    assert abs(azimuth[1]) == pytest.approx(90.0, abs=1e-6) and azimuth[1] < 0  # below: towards it
    assert horizontal_shift_m(10.0, geometry) == pytest.approx(10.0)
