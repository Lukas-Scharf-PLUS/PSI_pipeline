"""The two DEM copies SNAP reads: a coarse one for the coregistration, a fine one for the AOI.

SNAP uses the DEM in two places, with very different needs:

* **Coregistration** (Back-Geocoding + ESD) covers the whole split product of
  each swath (all its bursts: ESD uses the burst overlaps across the swath). Back-Geocoding
  projects every DEM point into both images, so its time and memory grow with the
  number of DEM points: with the 5 m city DSM it ran out of its 6 GB Java heap
  after 6.5 min at 70 % (the 30 m DEM takes 82 s). The coregistration does not
  need fine heights, so this copy is cut to the footprint of the reference
  products of all swaths (+ margin) and averaged to at most 1 arcsecond (~30 m,
  the Copernicus DEM's grid).
* **Topographic phase, heights and lat/lon** (TopoPhaseRemoval) only run on the
  AOI subset, so this copy is cut to the buffered AOI (+ margin) at the DEM's full
  resolution: a few MB even for the 5 m DSM.

Vertical datum: SNAP adds the EGM96 geoid to every external DEM in both
operators, and neither can switch it off (SNAP 14's Back-Geocoding and
TopoPhaseRemoval have no ``externalDEMApplyEGM`` parameter; measured: +44.85 m
on the 5 m DSM). For an ellipsoidal DEM the copies are
therefore converted to EGM96 geoid heights (h - N) with SNAP's own EGM96 grid
(``ww15mgh_b.zip`` in SNAP's auxdata folder; copied from the file named in
``SNAP_STAMPS_EGM96_GRID`` (set in the Docker image) or downloaded from ESA if missing),
so SNAP's addition gives back the ellipsoid heights exactly.

Both copies are uncompressed GeoTIFFs in ``snap/dem/``, the layout of
``cop_dem.tif`` that SNAP reads without problems. The input DEM is only read. A
sidecar file records the DEM, area, resolution and datum conversion of a copy,
so a restarted run reuses it and a changed config makes a new one.
"""

import json
import logging
import os
import shutil
import urllib.request
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

CROPPED_DEM_FOLDER = "dem"
# About 5 km: covers the small differences between the bursts of different dates,
# and SNAP's tile extension around the AOI.
DEM_MARGIN_DEG = 0.05
# Coarsest grid the coregistration needs: 1 arcsecond (~30 m), as the Copernicus DEM.
COREGISTRATION_DEM_RESOLUTION_DEG = 1.0 / 3600.0
# Corner attributes of SNAP's Abstracted_Metadata (lat/long of the four product corners).
CORNER_PREFIXES = ("first_near", "first_far", "last_near", "last_far")
# SNAP's EGM96 geoid grid: where SNAP keeps it in its user folder and where it downloads it.
EGM96_GRID_PATH = Path("auxdata") / "dem" / "egm96" / "ww15mgh_b.zip"
EGM96_GRID_URL = "http://step.esa.int/auxdata/dem/egm96/ww15mgh_b.zip"
# Environment variable with the path of a local copy of the grid. The Docker image sets it,
# so a run there copies the grid instead of downloading it (no internet needed).
EGM96_GRID_COPY_ENV = "SNAP_STAMPS_EGM96_GRID"
DOWNLOAD_TIMEOUT_SECONDS = 120
# The .grd text starts with: south north west east lat-spacing lon-spacing.
EGM96_HEADER_VALUES = 6


def ensure_egm96_grid(snap_userdir):
    """Return SNAP's EGM96 grid file in ``snap_userdir``, putting it there first if needed.

    A missing grid is copied from the file named in the environment variable
    ``SNAP_STAMPS_EGM96_GRID`` if that is set, otherwise downloaded from ESA.

    Raises
    ------
    RuntimeError
        If ``SNAP_STAMPS_EGM96_GRID`` names a file that does not exist, or the grid
        cannot be downloaded (copy it there by hand).
    """
    grid_file = Path(snap_userdir) / EGM96_GRID_PATH
    if grid_file.exists():
        return grid_file
    grid_file.parent.mkdir(parents=True, exist_ok=True)
    local_copy = os.environ.get(EGM96_GRID_COPY_ENV)
    if local_copy:
        # No silent fallback to the download: a wrong path in the image should be fixed.
        if not Path(local_copy).is_file():
            raise RuntimeError(f"{EGM96_GRID_COPY_ENV} is {local_copy}, but that file does not exist")
        shutil.copyfile(local_copy, grid_file)
        logger.info("Copied SNAP's EGM96 grid from %s", local_copy)
        return grid_file
    logger.info("Downloading SNAP's EGM96 grid from %s", EGM96_GRID_URL)
    try:
        with urllib.request.urlopen(EGM96_GRID_URL, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
            data = response.read()
    except OSError as error:
        raise RuntimeError(f"Could not download {EGM96_GRID_URL} ({error}); copy ww15mgh_b.zip "
                           f"(e.g. from another run's snap_userdir) to {grid_file}") from error
    grid_file.write_bytes(data)
    return grid_file


def read_egm96_grid(grid_file):
    """Read SNAP's ``ww15mgh_b.zip`` and return ``(north, west, spacing, undulation)``.

    ``undulation`` is a (lat x lon) array in metres, row 0 at ``north``, columns
    from ``west`` eastwards, both axes ``spacing`` degrees apart.
    """
    with zipfile.ZipFile(grid_file) as archive:
        text = archive.read(archive.namelist()[0]).decode("ascii")
    values = np.array(text.split(), dtype=float)
    south, north, west, east, lat_spacing, lon_spacing = values[:EGM96_HEADER_VALUES]
    rows = int(round((north - south) / lat_spacing)) + 1
    columns = int(round((east - west) / lon_spacing)) + 1
    undulation = values[EGM96_HEADER_VALUES:].reshape(rows, columns)
    return north, west, lat_spacing, undulation


def egm96_undulation(lon, lat, grid):
    """Bilinear EGM96 geoid undulation N (m) on the grid ``lat`` (rows) x ``lon`` (columns).

    ``lon`` and ``lat`` are 1-D arrays of the pixel-centre coordinates.
    """
    north, west, spacing, undulation = grid
    row = (north - np.asarray(lat, dtype=float)) / spacing
    column = (np.asarray(lon, dtype=float) - west) % 360.0 / spacing
    # Clip so that the +1 neighbour exists at the last row/column (south pole, 360°).
    row0 = np.clip(np.floor(row).astype(int), 0, undulation.shape[0] - 2)
    column0 = np.clip(np.floor(column).astype(int), 0, undulation.shape[1] - 2)
    row_weight, column_weight = (row - row0)[:, None], (column - column0)[None, :]
    corner = lambda r, c: undulation[np.ix_(r, c)]
    return ((1 - row_weight) * (1 - column_weight) * corner(row0, column0)
            + (1 - row_weight) * column_weight * corner(row0, column0 + 1)
            + row_weight * (1 - column_weight) * corner(row0 + 1, column0)
            + row_weight * column_weight * corner(row0 + 1, column0 + 1))


def subtract_geoid(dem_file, grid_file):
    """Turn the ellipsoid heights of ``dem_file`` into EGM96 geoid heights, in place (no-data kept)."""
    from osgeo import gdal

    dataset = gdal.Open(str(dem_file), gdal.GA_Update)
    band = dataset.GetRasterBand(1)
    heights = band.ReadAsArray().astype(np.float64)
    left, pixel_width, _, top, _, pixel_height = dataset.GetGeoTransform()
    lon = left + (np.arange(dataset.RasterXSize) + 0.5) * pixel_width
    lat = top + (np.arange(dataset.RasterYSize) + 0.5) * pixel_height
    valid = heights != band.GetNoDataValue() if band.GetNoDataValue() is not None else np.isfinite(heights)
    heights[valid] -= egm96_undulation(lon, lat, read_egm96_grid(grid_file))[valid]
    band.WriteArray(heights.astype(np.float32))
    dataset = None  # closes and flushes the file


def read_footprint(dim_file):
    """Return the lon/lat bounds ``(west, south, east, north)`` of a BEAM-DIMAP product.

    Uses the four corner coordinates in SNAP's Abstracted_Metadata
    (``first_near_lat``, ``first_near_long``, ...), which cover all bursts of a
    split TOPS product.

    Raises
    ------
    ValueError
        If one of the corner attributes is missing.
    """
    values = {}
    for element in ElementTree.parse(dim_file).iter("MDATTR"):
        name = element.get("name", "")
        if any(name.startswith(prefix) for prefix in CORNER_PREFIXES):
            values[name] = float(element.text)
    names = [f"{prefix}_{axis}" for prefix in CORNER_PREFIXES for axis in ("lat", "long")]
    missing = [name for name in names if name not in values]
    if missing:
        raise ValueError(f"{dim_file} has no corner coordinates {missing} in its Abstracted_Metadata")
    lons = [values[f"{prefix}_long"] for prefix in CORNER_PREFIXES]
    lats = [values[f"{prefix}_lat"] for prefix in CORNER_PREFIXES]
    return min(lons), min(lats), max(lons), max(lats)


def expand_bounds(bounds, margin_deg):
    """Return ``bounds`` (west, south, east, north) grown by ``margin_deg`` on every side."""
    west, south, east, north = bounds
    return west - margin_deg, south - margin_deg, east + margin_deg, north + margin_deg


def union_bounds(bounds_list):
    """Return the bounds ``(west, south, east, north)`` that enclose all given bounds."""
    wests, souths, easts, norths = zip(*bounds_list)
    return min(wests), min(souths), max(easts), max(norths)


def raster_bounds(dataset):
    """Return the lon/lat bounds ``(west, south, east, north)`` of a north-up GDAL dataset."""
    left, pixel_width, _, top, _, pixel_height = dataset.GetGeoTransform()
    right = left + pixel_width * dataset.RasterXSize
    bottom = top + pixel_height * dataset.RasterYSize
    return min(left, right), min(top, bottom), max(left, right), max(top, bottom)


def covers(outer, inner):
    """True if the bounds ``outer`` contain the bounds ``inner`` completely."""
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def crop_dem(dem_file, bounds, output_file, coarsest_pixel_deg=None, geoid_grid=None):
    """Write the part of ``dem_file`` inside ``bounds`` to ``output_file`` and return its path.

    Parameters
    ----------
    dem_file : Path
        Input DEM (lon/lat grid); only read.
    bounds : tuple
        ``(west, south, east, north)`` in degrees.
    output_file : Path
        The copy (GeoTIFF).
    coarsest_pixel_deg : float, optional
        If the DEM's pixels are smaller than this, they are averaged to this size.
    geoid_grid : Path, optional
        SNAP's EGM96 grid: converts ellipsoid heights to EGM96 geoid heights.

    The copy is reused if its sidecar file names the same DEM, bounds, resolution
    and conversion.

    Raises
    ------
    ValueError
        If the DEM does not cover ``bounds`` completely (SNAP would leave the
        missing area without valid pixels).
    RuntimeError
        If GDAL cannot write the copy.
    """
    from osgeo import gdal

    gdal.UseExceptions()
    output_file = Path(output_file)
    sidecar = output_file.with_suffix(".source.json")
    source = {"dem_file": str(dem_file), "bounds": [round(value, 6) for value in bounds],
              "coarsest_pixel_deg": coarsest_pixel_deg,
              "ellipsoid_to_egm96": geoid_grid is not None}
    if output_file.exists() and sidecar.exists() and json.loads(sidecar.read_text()) == source:
        logger.info("DEM copy exists: %s", output_file)
        return output_file

    # Keep the dataset in a variable: bands of a garbage-collected dataset are invalid.
    dataset = gdal.Open(str(dem_file))
    dem_bounds = raster_bounds(dataset)
    if not covers(dem_bounds, bounds):
        raise ValueError(f"The DEM {dem_file} (bounds {dem_bounds}) does not cover the area SNAP needs "
                         f"{tuple(bounds)}; use a larger DEM")
    options = {}
    pixel_deg = abs(dataset.GetGeoTransform()[1])
    if coarsest_pixel_deg is not None and pixel_deg < coarsest_pixel_deg:
        options = {"xRes": coarsest_pixel_deg, "yRes": coarsest_pixel_deg, "resampleAlg": "average"}
    output_file.parent.mkdir(parents=True, exist_ok=True)
    west, south, east, north = bounds
    # No creation options: an uncompressed, striped GeoTIFF like cop_dem.tif.
    copy = gdal.Translate(str(output_file), dataset, projWin=[west, north, east, south], **options)
    if copy is None:
        raise RuntimeError(f"GDAL could not write the DEM copy {output_file}")
    size = (copy.RasterXSize, copy.RasterYSize)
    copy = None  # closes and flushes the file
    if geoid_grid is not None:
        subtract_geoid(output_file, geoid_grid)
    sidecar.write_text(json.dumps(source) + "\n")
    logger.info("DEM copy for SNAP: %s (%d x %d pixels%s%s, %.2f GB)", output_file, size[0], size[1],
                ", averaged to %.1f arcsec" % (coarsest_pixel_deg * 3600) if options else "",
                ", converted to EGM96 geoid heights" if geoid_grid is not None else "",
                output_file.stat().st_size / 1024**3)
    return output_file


def coregistration_dem(dem_file, reference_products, output_dir, geoid_grid=None):
    """DEM copy for Back-Geocoding: footprint of all reference products + margin, at most 1 arcsecond pixels.

    ``reference_products``: the reference product (BEAM-DIMAP ``.dim``) of every swath.
    ``geoid_grid``: SNAP's EGM96 grid if the DEM holds ellipsoid heights (see module docstring).
    """
    footprint = union_bounds([read_footprint(product) for product in reference_products])
    bounds = expand_bounds(footprint, DEM_MARGIN_DEG)
    output_file = Path(output_dir) / f"{Path(dem_file).stem}_coregistration.tif"
    return crop_dem(dem_file, bounds, output_file, coarsest_pixel_deg=COREGISTRATION_DEM_RESOLUTION_DEG,
                    geoid_grid=geoid_grid)


def topography_dem(dem_file, aoi_bounds, output_dir, geoid_grid=None):
    """DEM copy for TopoPhaseRemoval on the AOI subset: buffered AOI + margin, full resolution.

    ``aoi_bounds`` is ``(west, south, east, north)`` of the buffered AOI; ``geoid_grid``
    as in :func:`coregistration_dem`.
    """
    bounds = expand_bounds(aoi_bounds, DEM_MARGIN_DEG)
    output_file = Path(output_dir) / f"{Path(dem_file).stem}_aoi.tif"
    return crop_dem(dem_file, bounds, output_file, geoid_grid=geoid_grid)
