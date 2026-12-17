"""Export step: PS points with velocity and displacement time series.

Reads pystamps' results from the StaMPS folder (MATLAB ``.mat`` files) and
writes one GeoParquet file with a row per persistent scatterer (PS):

    point_id, lon, lat, height_m             estimated position and height of the scatterer
    lon_dem, lat_dem, height_dem_m           pixel centre as SNAP geocoded it, at the DEM height
    dem_error_m                              height_m - height_dem_m (see ps_geolocation.py)
    coherence, velocity_mm_yr, velocity_fit_mm_yr
    atmosphere_rms_mm                        only with export.atmosphere_filter
    <YYYYMMDD> ...  (LOS displacement in mm per date, reference date = 0)

The time series follow StaMPS' "v-dso" product (``ps_plot('v-dso')``), or
"v-do" without the atmosphere filter:

- unwrapped phase (``phuw2.mat``) minus the phase of the look-angle (DEM)
  error (``scla2.mat``)                         -> "d"
- minus the spatially correlated noise (atmosphere) of StaMPS step 8, which
  pystamps does not run (atmosphere_filter.py)  -> "s"
- minus a plane (orbit ramp) fitted per interferogram over all PS -> "o"
- minus the mean of the reference PS per interferogram (``ref_*`` parameters;
  default: all PS, so the AOI average is the zero line)

``atmosphere_rms_mm`` is the RMS over all dates of what the filter removed.

Phase is converted to line-of-sight (LOS) displacement with
``d = -phase * lambda / (4 pi)``: positive = towards the satellite, the EGMS
convention (and StaMPS' "positive values are toward the satellite").

``velocity_mm_yr`` is pystamps' own weighted fit (``mean_v.mat``, computed
without the atmosphere filter); ``velocity_fit_mm_yr`` is an unweighted linear
fit to the exported time series, as the EGMS ``VEL_*`` columns are computed.
They should agree closely.

``height_dem_m`` is the DEM height of the pixel as SNAP exported it, above the
WGS84 ellipsoid (with ``paths.dem_vertical_datum`` set correctly: SNAP converts
geoid heights with EGM96 and leaves ellipsoidal DEMs as they are).

With ``pystamps.merge_parts`` > 1 the results of the parts are aligned and joined
first (stamps_parts.py); everything else is the same as for one dataset.

Memory: the phase is kept as float32 (one copy of PS x dates per step), so about
a million PS x 208 dates need a few GB instead of ~15 GB.
"""

import datetime
import logging
import math
from pathlib import Path

import numpy as np

from .atmosphere_filter import estimate_scn
from .ps_geolocation import corrected_lonlat, dem_error_m, viewing_geometry
from .stamps_parts import join_part_results, part_folder, read_plan

logger = logging.getLogger(__name__)

POINTS_FILE_NAME = "ps_points.parquet"
DAYS_PER_YEAR = 365.25
MM_PER_M = 1000.0
# Length of one degree of latitude (and of longitude at the equator), for log messages only.
METRES_PER_DEGREE = 111_195.0
# MATLAB datenum counts days from year 0; Python ordinals from year 1 (366 days later).
MATLAB_DATENUM_OFFSET = 366


def read_mat(path):
    """Read a StaMPS/pystamps ``.mat`` file (MATLAB v5 or v7.3) into a dict."""
    from pystamps.io.mat import read_mat as pystamps_read_mat

    return pystamps_read_mat(path)


def as_ps_matrix(values, n_ps, name, dtype=np.float64):
    """Return ``values`` as float array with one row per PS (transposes if stored the other way).

    Raises
    ------
    ValueError
        If neither axis has ``n_ps`` entries.
    """
    array = np.asarray(values, dtype=dtype)
    if array.ndim == 1:
        array = array.reshape(-1, 1)
    if array.shape[0] == n_ps:
        return array
    if array.shape[1] == n_ps:
        return array.T
    raise ValueError(f"{name} has shape {array.shape}, expected {n_ps} PS on one axis")


def datenum_to_date(datenum):
    """Convert a MATLAB datenum (StaMPS ``day``) to a ``datetime.date``."""
    return datetime.date.fromordinal(int(round(float(datenum))) - MATLAB_DATENUM_OFFSET)


def remove_plane(phase, xy_m):
    """Remove a least-squares plane a*x + b*y + c from every column (interferogram) of ``phase``.

    Same as StaMPS' 'o' option / pystamps' deramp (x, y in km). Columns with
    NaN values are fitted on their valid PS only.
    """
    design = np.column_stack((xy_m / 1000.0, np.ones(len(xy_m))))
    result = phase.copy()
    for column in range(phase.shape[1]):
        valid = np.isfinite(phase[:, column])
        if valid.sum() <= design.shape[1]:
            continue
        coefficients, *_ = np.linalg.lstsq(design[valid], phase[valid, column], rcond=None)
        result[valid, column] -= design[valid] @ coefficients
    return result


def parameter_value(parameters, name):
    """Return the StaMPS parameter ``name`` from ``parms.mat`` as a float.

    Raises
    ------
    KeyError
        If parms.mat does not contain the parameter.
    """
    if name not in parameters:
        raise KeyError(f"parms.mat has no parameter '{name}' (rerun the stamps step to rewrite it)")
    return float(np.asarray(parameters[name]).reshape(-1)[0])


def reference_indices(lonlat, parameters):
    """Return the indices of the reference PS (lon/lat box of ``ref_lon``/``ref_lat``; default all PS).

    Only the box is supported here (not ``ref_radius``); the export refuses a
    radius so the time series never silently use a different reference than pystamps.

    Raises
    ------
    ValueError
        If ``ref_radius`` is finite (not supported by this export).
    """
    ref_radius = float(np.asarray(parameters.get("ref_radius", math.inf)).reshape(-1)[0])
    if math.isfinite(ref_radius):
        raise ValueError("stamps.parameters.ref_radius is not supported by the export; use ref_lon/ref_lat")
    ref_lon = np.asarray(parameters.get("ref_lon", [-math.inf, math.inf]), dtype=float).reshape(-1)
    ref_lat = np.asarray(parameters.get("ref_lat", [-math.inf, math.inf]), dtype=float).reshape(-1)
    inside = ((lonlat[:, 0] > ref_lon[0]) & (lonlat[:, 0] < ref_lon[1])
              & (lonlat[:, 1] > ref_lat[0]) & (lonlat[:, 1] < ref_lat[1]))
    indices = np.flatnonzero(inside)
    return indices if indices.size else np.arange(len(lonlat))


def linear_velocity(displacement_mm, years):
    """Least-squares slope (mm/yr) of every row of ``displacement_mm`` against ``years``."""
    centred_time = years - years.mean()
    centred = displacement_mm - displacement_mm.mean(axis=1, keepdims=True)
    return centred @ centred_time / (centred_time @ centred_time)


def phase_to_mm(phase, wavelength):
    """Convert interferometric phase (rad) to LOS displacement (mm, positive towards the satellite)."""
    return -phase * wavelength / (4 * math.pi) * MM_PER_M


def load_ps_results(stamps_dir):
    """Read the pystamps results needed for the export and return them as a dict of arrays.

    ``phase`` (float32, PS x dates) is the unwrapped phase minus the phase of the
    look-angle (DEM) error, StaMPS' "d" ("u-d" in ``ps_plot``).
    """
    stamps_dir = Path(stamps_dir)
    ps = read_mat(stamps_dir / "ps2.mat")
    n_ps = int(np.asarray(ps["n_ps"]).reshape(-1)[0])
    lonlat = as_ps_matrix(ps["lonlat"], n_ps, "ps2.lonlat")
    xy = as_ps_matrix(ps["xy"], n_ps, "ps2.xy")[:, 1:3]
    days = np.asarray(ps["day"], dtype=float).reshape(-1)
    parameters = read_mat(stamps_dir / "parms.mat")
    results = {
        "n_ps": n_ps,
        "lonlat": lonlat,
        "xy": xy,
        "days": days,
        "master_ix": int(np.asarray(ps["master_ix"]).reshape(-1)[0]),  # 1-based, MATLAB style
        "ij": as_ps_matrix(ps["ij"], n_ps, "ps2.ij"),  # number, azimuth line, range sample
        "phase": (as_ps_matrix(read_mat(stamps_dir / "phuw2.mat")["ph_uw"], n_ps, "phuw2.ph_uw", np.float32)
                  - as_ps_matrix(read_mat(stamps_dir / "scla2.mat")["ph_scla"], n_ps, "scla2.ph_scla", np.float32)),
        "mean_v": as_ps_matrix(read_mat(stamps_dir / "mean_v.mat")["m"], n_ps, "mean_v.m"),
        "coherence": as_ps_matrix(read_mat(stamps_dir / "pm2.mat")["coh_ps"], n_ps, "pm2.coh_ps")[:, 0],
        # Look-angle (DEM) error of step 7, rad per m of baseline (see ps_geolocation.py).
        "k_ps_uw": as_ps_matrix(read_mat(stamps_dir / "scla2.mat")["K_ps_uw"], n_ps, "scla2.K_ps_uw")[:, 0],
        "mean_range": float(np.asarray(ps["mean_range"]).reshape(-1)[0]),
        "mean_incidence": float(np.asarray(ps["mean_incidence"]).reshape(-1)[0]),
        "wavelength": parameter_value(parameters, "lambda"),
        "heading": parameter_value(parameters, "heading"),
        "parameters": parameters,
    }
    hgt_file = stamps_dir / "hgt2.mat"
    results["height"] = (as_ps_matrix(read_mat(hgt_file)["hgt"], n_ps, "hgt2.hgt")[:, 0]
                         if hgt_file.exists() else np.full(n_ps, np.nan))
    return results


def displacement_mm(phase, results):
    """Turn a phase (PS x dates, DEM error already removed) into exported displacements (mm).

    Removes a plane per interferogram ("o"), references every date to the mean of
    the reference PS and sets the reference date to zero.
    """
    phase = remove_plane(phase, results["xy"])
    reference = reference_indices(results["lonlat"], results["parameters"])
    phase = phase - np.nanmean(phase[reference], axis=0, keepdims=True)
    # The reference date's column is zero by definition (its interferogram with itself).
    phase[:, results["master_ix"] - 1] = 0.0
    return phase_to_mm(phase, results["wavelength"])


def build_point_table(results, atmosphere_filter=True):
    """Return a pandas DataFrame with one row per PS (see module docstring for the columns).

    Parameters
    ----------
    results : dict
        Output of :func:`load_ps_results`.
    atmosphere_filter : bool
        Remove the spatially correlated noise (StaMPS step 8) from the time series.
    """
    import pandas as pd

    phase = results["phase"]  # "d": DEM error removed
    displacement = displacement_mm(phase, results)  # "v-do"
    atmosphere_rms = None
    if atmosphere_filter:
        scn = estimate_scn(phase, results["days"], results["master_ix"] - 1, results["xy"],
                           parameter_value(results["parameters"], "scn_wavelength"),
                           parameter_value(results["parameters"], "scn_time_win"))
        filtered = displacement_mm(phase - scn, results)  # "v-dso"
        atmosphere_rms = np.sqrt(np.nanmean((displacement - filtered) ** 2, axis=1))
        displacement = filtered

    dates = [datenum_to_date(day) for day in results["days"]]
    years = np.array([(date - dates[0]).days / DAYS_PER_YEAR for date in dates])
    # mean_v.m = [offset, velocity in rad/day] per PS (pystamps' weighted fit).
    velocity = phase_to_mm(results["mean_v"][:, 1], results["wavelength"]) * DAYS_PER_YEAR

    geometry = viewing_geometry(results["mean_range"], results["mean_incidence"], results["heading"])
    height_error = dem_error_m(results["k_ps_uw"], results["wavelength"], geometry)
    lon_dem, lat_dem = results["lonlat"][:, 0], results["lonlat"][:, 1]
    lon, lat = corrected_lonlat(lon_dem, lat_dem, height_error, geometry)

    columns = {
        "point_id": np.arange(1, results["n_ps"] + 1),
        "lon": lon,
        "lat": lat,
        "height_m": results["height"] + height_error,
        "lon_dem": lon_dem,
        "lat_dem": lat_dem,
        "height_dem_m": results["height"],
        "dem_error_m": height_error,
        "coherence": results["coherence"],
        "velocity_mm_yr": velocity,
        "velocity_fit_mm_yr": linear_velocity(displacement, years),
    }
    if atmosphere_rms is not None:
        columns["atmosphere_rms_mm"] = atmosphere_rms
    table = pd.DataFrame(columns)
    date_columns = pd.DataFrame(displacement.astype(np.float32, copy=False),
                                columns=[date.strftime("%Y%m%d") for date in dates])
    return pd.concat([table, date_columns], axis=1)


def write_points(table, path):
    """Write the point table as GeoParquet (EPSG:4326 point geometry) and return the path."""
    import geopandas

    frame = geopandas.GeoDataFrame(table, geometry=geopandas.points_from_xy(table["lon"], table["lat"]),
                                   crs="EPSG:4326")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path)
    return path


def load_results(config):
    """Return the pystamps results of the run: of the StaMPS folder, or of its parts joined.

    Raises
    ------
    FileNotFoundError
        If ``pystamps.merge_parts`` > 1 but the stamps step has not made the parts.
    ValueError
        If the parts on disk do not match ``pystamps.merge_parts``.
    """
    if config.pystamps.merge_parts == 1:
        return load_ps_results(config.stamps_dir)
    plan = read_plan(config.stamps_dir)
    if plan is None:
        raise FileNotFoundError(f"No parts in {config.stamps_dir} (pystamps.merge_parts is "
                                f"{config.pystamps.merge_parts}): run the 'stamps' step first")
    if len(plan) != config.pystamps.merge_parts:
        raise ValueError(f"The stamps step made {len(plan)} parts, but pystamps.merge_parts is "
                         f"{config.pystamps.merge_parts}: run the 'stamps' step again")
    return join_part_results([load_ps_results(part_folder(config.stamps_dir, part)) for part in plan], plan)


def run_export(config):
    """Pipeline step 'export': write ``results/ps_points.parquet`` from the pystamps results."""
    results = load_results(config)
    table = build_point_table(results, atmosphere_filter=config.export.atmosphere_filter)
    path = write_points(table, config.results_dir / POINTS_FILE_NAME)
    difference = (table["velocity_mm_yr"] - table["velocity_fit_mm_yr"]).abs()
    logger.info("Exported %d PS to %s; velocity median %.2f mm/yr (IQR %.2f..%.2f); "
                "pystamps vs. unweighted fit: median |difference| %.3f mm/yr",
                len(table), path, table["velocity_mm_yr"].median(), table["velocity_mm_yr"].quantile(0.25),
                table["velocity_mm_yr"].quantile(0.75), difference.median())
    shift = np.hypot((table["lon"] - table["lon_dem"]) * np.cos(np.radians(table["lat"])), table["lat"] - table["lat_dem"])
    logger.info("Estimated height above the DEM: median %.1f m, 1-99 %% %.1f..%.1f m; "
                "position shift median %.1f m",
                table["dem_error_m"].median(), table["dem_error_m"].quantile(0.01),
                table["dem_error_m"].quantile(0.99), (shift * METRES_PER_DEGREE).median())
    if "atmosphere_rms_mm" in table:
        logger.info("Atmosphere filter (StaMPS step 8): removed median %.2f mm RMS per point",
                    table["atmosphere_rms_mm"].median())
