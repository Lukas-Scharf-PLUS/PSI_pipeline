"""Estimated height and corrected position of every persistent scatterer (PS).

SNAP geocodes the centre of every pixel at the height of the DEM. A PS is
often higher or lower than the DEM there (a roof edge, a façade, a lamp post,
or a smoothed-out building in a 30 m DEM). StaMPS estimates this difference
from the phase: the look-angle (DEM) error ``K_ps_uw`` of step 7
(``scla2.mat``), in radians per metre of perpendicular baseline. StaMPS itself
only plots it in rad/m (``ps_plot('d')``); this module converts it to metres
and moves the point to where a scatterer at that height is:

    dem_error_m = -K_ps_uw * wavelength * R * sin(incidence) / (4 pi)
    shift_m     = dem_error_m / tan(incidence), horizontally in the look
                  direction (away from the satellite for a positive error)

A pixel is a fixed range from the satellite; along that range circle a higher
point lies further from the satellite, so SNAP, which assumed the DEM height,
put a higher scatterer too close to the satellite.

R (slant range) and the incidence angle are StaMPS' mean values of the dataset
(``ps2.mat``: ``mean_range``, ``mean_incidence``); across a small AOI they
change by well under 1 %, i.e. centimetres of height. The heading is the
``heading`` parameter that StaMPS copies from the .par file; Sentinel-1 looks to
the right, so the look direction is heading + 90°.

The sign was checked on the 2020–2024 run (Copernicus DEM) against the BEV
DSM: PS whose DSM height is above the 30 m DEM get positive errors (median
-0.4 m for DSM - DEM < -5 m up to +3.1 m for DSM - DEM > 25 m).

The estimate is relative: StaMPS references the phase to the mean of the
reference PS, so the mean DEM error over the AOI is zero (fine for a DEM
without an offset). Not included (see the PSI pipeline InSAR_pipeline_new for
those): sub-pixel position, timing corrections, atmospheric and tidal delays.
"""

import math
from dataclasses import dataclass

import numpy as np

# Sentinel-1 looks to the right of its flight direction.
LOOK_DIRECTION_OFFSET_DEG = 90.0


@dataclass(frozen=True)
class ViewingGeometry:
    """Mean radar geometry of the AOI."""

    slant_range_m: float
    incidence_rad: float
    # Horizontal direction from the satellite towards the ground, degrees clockwise from north.
    look_azimuth_deg: float


def viewing_geometry(mean_range_m, mean_incidence_rad, heading_deg):
    """Return the :class:`ViewingGeometry` from StaMPS' mean range/incidence and the heading.

    Raises
    ------
    ValueError
        If the range or incidence angle is not positive (e.g. missing in ps2.mat).
    """
    if not (mean_range_m > 0 and 0 < mean_incidence_rad < math.pi / 2):
        raise ValueError(f"Invalid viewing geometry: mean_range {mean_range_m} m, "
                         f"mean_incidence {mean_incidence_rad} rad (ps2.mat)")
    look_azimuth = (heading_deg + LOOK_DIRECTION_OFFSET_DEG) % 360.0
    return ViewingGeometry(float(mean_range_m), float(mean_incidence_rad), look_azimuth)


def _metres_per_look_angle_unit(wavelength_m, geometry):
    """Height difference (m) per unit of StaMPS' look-angle error (rad per m of baseline), without the sign."""
    return wavelength_m * geometry.slant_range_m * math.sin(geometry.incidence_rad) / (4 * math.pi)


def dem_error_m(look_angle_error, wavelength_m, geometry):
    """Convert StaMPS' look-angle error (rad per m of baseline) to a height difference in metres.

    Positive = the scatterer is above the DEM.
    """
    return -np.asarray(look_angle_error, dtype=float) * _metres_per_look_angle_unit(wavelength_m, geometry)


def look_angle_error(height_error_m, wavelength_m, geometry):
    """Inverse of :func:`dem_error_m`: the look-angle error (rad per m of baseline) of a height difference."""
    return -np.asarray(height_error_m, dtype=float) / _metres_per_look_angle_unit(wavelength_m, geometry)


def horizontal_shift_m(height_error_m, geometry):
    """Horizontal distance (m) from the DEM-based position to the scatterer, along the look direction."""
    return np.asarray(height_error_m, dtype=float) / math.tan(geometry.incidence_rad)


def corrected_lonlat(lon, lat, height_error_m, geometry):
    """Move every point by its horizontal shift along the look direction; return ``(lon, lat)``.

    Uses the WGS84 geodesic (pyproj); a negative shift moves towards the satellite.
    """
    from pyproj import Geod

    lon = np.asarray(lon, dtype=float)
    shift = horizontal_shift_m(height_error_m, geometry)
    azimuth = np.full(lon.shape, geometry.look_azimuth_deg)
    new_lon, new_lat, _ = Geod(ellps="WGS84").fwd(lon, np.asarray(lat, dtype=float), azimuth, shift)
    return np.asarray(new_lon), np.asarray(new_lat)
