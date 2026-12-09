"""Export step: PS points with velocity and displacement time series.

Reads pystamps' results from the StaMPS folder (MATLAB ``.mat`` files) and
writes one GeoParquet file with a row per persistent scatterer (PS):

    point_id, lon, lat, height_dem_m, coherence, velocity_mm_yr, velocity_fit_mm_yr,
    <YYYYMMDD> ...  (LOS displacement in mm per date, reference date = 0)

The values follow StaMPS' "v-do" product (``ps_plot('v-do')``), the same one
pystamps uses for its mean velocity (``mean_v.mat``):

- unwrapped phase (``phuw2.mat``) minus the phase of the spatially correlated
  look-angle (DEM) error (``scla2.mat``)        -> "d"
- minus a plane (orbit ramp) fitted per interferogram over all PS -> "o"
- minus the mean of the reference PS per interferogram (``ref_*`` parameters;
  default: all PS, so the AOI average is the zero line)

Phase is converted to line-of-sight (LOS) displacement with
``d = -phase * lambda / (4 pi)``: positive = towards the satellite, the EGMS
convention (and StaMPS' "positive values are toward the satellite").

``velocity_mm_yr`` is pystamps' own weighted fit (``mean_v.mat``);
``velocity_fit_mm_yr`` is an unweighted linear fit to the exported time series,
as the EGMS ``VEL_*`` columns are computed. They should agree closely.

``height_dem_m`` is the DEM height of the pixel as SNAP exported it: an
ellipsoidal (WGS84) height, because SNAP adds its EGM96 geoid to the DEM
(about +45 m in Vienna compared with the Copernicus DEM's EGM2008 heights).
"""

import datetime
import logging
import math
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

POINTS_FILE_NAME = "ps_points.parquet"
DAYS_PER_YEAR = 365.25
MM_PER_M = 1000.0
# MATLAB datenum counts days from year 0; Python ordinals from year 1 (366 days later).
MATLAB_DATENUM_OFFSET = 366


def read_mat(path):
    """Read a StaMPS/pystamps ``.mat`` file (MATLAB v5 or v7.3) into a dict."""
    from pystamps.io.mat import read_mat as pystamps_read_mat

    return pystamps_read_mat(path)


def as_ps_matrix(values, n_ps, name):
    """Return ``values`` as float array with one row per PS (transposes if stored the other way).

    Raises
    ------
    ValueError
        If neither axis has ``n_ps`` entries.
    """
    array = np.asarray(values, dtype=np.float64)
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
    """Read the pystamps results needed for the export and return them as a dict of arrays."""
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
        "ph_uw": as_ps_matrix(read_mat(stamps_dir / "phuw2.mat")["ph_uw"], n_ps, "phuw2.ph_uw"),
        "ph_scla": as_ps_matrix(read_mat(stamps_dir / "scla2.mat")["ph_scla"], n_ps, "scla2.ph_scla"),
        "mean_v": as_ps_matrix(read_mat(stamps_dir / "mean_v.mat")["m"], n_ps, "mean_v.m"),
        "coherence": as_ps_matrix(read_mat(stamps_dir / "pm2.mat")["coh_ps"], n_ps, "pm2.coh_ps")[:, 0],
        "wavelength": float(np.asarray(parameters["lambda"]).reshape(-1)[0]),
        "parameters": parameters,
    }
    hgt_file = stamps_dir / "hgt2.mat"
    results["height"] = (as_ps_matrix(read_mat(hgt_file)["hgt"], n_ps, "hgt2.hgt")[:, 0]
                         if hgt_file.exists() else np.full(n_ps, np.nan))
    return results


def build_point_table(results):
    """Return a pandas DataFrame with one row per PS (see module docstring for the columns)."""
    import pandas as pd

    # "v-do": DEM error removed, plane removed, referenced to the reference PS.
    phase = remove_plane(results["ph_uw"] - results["ph_scla"], results["xy"])
    reference = reference_indices(results["lonlat"], results["parameters"])
    phase = phase - np.nanmean(phase[reference], axis=0, keepdims=True)
    # The reference date's column is zero by definition (its interferogram with itself).
    phase[:, results["master_ix"] - 1] = 0.0
    displacement = phase_to_mm(phase, results["wavelength"])

    dates = [datenum_to_date(day) for day in results["days"]]
    years = np.array([(date - dates[0]).days / DAYS_PER_YEAR for date in dates])
    # mean_v.m = [offset, velocity in rad/day] per PS (pystamps' weighted fit).
    velocity = phase_to_mm(results["mean_v"][:, 1], results["wavelength"]) * DAYS_PER_YEAR

    table = pd.DataFrame({
        "point_id": np.arange(1, results["n_ps"] + 1),
        "lon": results["lonlat"][:, 0],
        "lat": results["lonlat"][:, 1],
        "height_dem_m": results["height"],
        "coherence": results["coherence"],
        "velocity_mm_yr": velocity,
        "velocity_fit_mm_yr": linear_velocity(displacement, years),
    })
    date_columns = pd.DataFrame(displacement.astype(np.float32),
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


def run_export(config):
    """Pipeline step 'export': write ``results/ps_points.parquet`` from the pystamps results."""
    results = load_ps_results(config.stamps_dir)
    table = build_point_table(results)
    path = write_points(table, config.results_dir / POINTS_FILE_NAME)
    difference = (table["velocity_mm_yr"] - table["velocity_fit_mm_yr"]).abs()
    logger.info("Exported %d PS to %s; velocity median %.2f mm/yr (IQR %.2f..%.2f); "
                "pystamps vs. unweighted fit: median |difference| %.3f mm/yr",
                len(table), path, table["velocity_mm_yr"].median(), table["velocity_mm_yr"].quantile(0.25),
                table["velocity_mm_yr"].quantile(0.75), difference.median())
