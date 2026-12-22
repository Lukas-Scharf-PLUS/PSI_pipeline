"""Tests for dem_crop.py: footprint of a SNAP product and the cropped DEM copy."""

import json

import numpy as np
import pytest

from snap_stamps.dem_crop import covers, crop_dem, expand_bounds, read_footprint, union_bounds

DIM_TEMPLATE = """<?xml version="1.0" encoding="ISO-8859-1"?>
<Dimap_Document name="test.dim">
  <Dataset_Sources>
    <MDElem name="metadata">
      <MDElem name="Abstracted_Metadata">
        <MDATTR name="first_near_lat" type="float64">47.86</MDATTR>
        <MDATTR name="first_near_long" type="float64">15.37</MDATTR>
        <MDATTR name="first_far_lat" type="float64">48.02</MDATTR>
        <MDATTR name="first_far_long" type="float64">16.62</MDATTR>
        <MDATTR name="last_near_lat" type="float64">48.19</MDATTR>
        <MDATTR name="last_near_long" type="float64">15.25</MDATTR>
        {last_far}
      </MDElem>
    </MDElem>
  </Dataset_Sources>
</Dimap_Document>
"""
LAST_FAR = ('<MDATTR name="last_far_lat" type="float64">48.35</MDATTR>'
            '<MDATTR name="last_far_long" type="float64">16.53</MDATTR>')


def test_read_footprint_uses_the_four_corners(tmp_path):
    dim_file = tmp_path / "reference.dim"
    dim_file.write_text(DIM_TEMPLATE.format(last_far=LAST_FAR))
    assert read_footprint(dim_file) == (15.25, 47.86, 16.62, 48.35)


def test_read_footprint_without_corners_raises(tmp_path):
    dim_file = tmp_path / "reference.dim"
    dim_file.write_text(DIM_TEMPLATE.format(last_far=""))
    with pytest.raises(ValueError, match="last_far_lat"):
        read_footprint(dim_file)


def test_union_bounds_encloses_all_swaths():
    iw1, iw2 = (15.30, 47.86, 16.55, 48.35), (16.40, 47.90, 17.70, 48.40)
    assert union_bounds([iw1, iw2]) == (15.30, 47.86, 17.70, 48.40)
    assert union_bounds([iw1]) == iw1


def test_expand_bounds_and_covers():
    bounds = expand_bounds((16.0, 48.0, 16.5, 48.3), 0.1)
    assert bounds == pytest.approx((15.9, 47.9, 16.6, 48.4))
    assert covers(bounds, (16.0, 48.0, 16.5, 48.3))
    assert not covers((16.0, 48.0, 16.5, 48.3), bounds)


def _write_dem(path):
    """A 100 x 50 pixel DEM over lon 16..17, lat 48..48.5 whose value is its column index."""
    from osgeo import gdal

    gdal.UseExceptions()
    dataset = gdal.GetDriverByName("GTiff").Create(str(path), 100, 50, 1, gdal.GDT_Float32)
    dataset.SetGeoTransform((16.0, 0.01, 0.0, 48.5, 0.0, -0.01))
    # No coordinate system: the crop works on the geotransform only, and setting one
    # would need the PROJ database, which some sandboxes cannot open.
    band = dataset.GetRasterBand(1)
    band.SetNoDataValue(-32768.0)
    band.WriteArray(np.tile(np.arange(100, dtype=np.float32), (50, 1)))
    dataset = None
    return path


def test_crop_dem_writes_the_window_and_reuses_it(tmp_path):
    from osgeo import gdal

    dem_file = _write_dem(tmp_path / "dem.tif")
    output = tmp_path / "snap" / "dem" / "dem_crop.tif"
    crop_dem(dem_file, (16.2, 48.1, 16.5, 48.3), output)

    cropped = gdal.Open(str(output))
    assert (cropped.RasterXSize, cropped.RasterYSize) == (30, 20)
    assert cropped.GetGeoTransform()[0] == pytest.approx(16.2)
    assert cropped.GetRasterBand(1).GetNoDataValue() == -32768.0
    assert cropped.GetRasterBand(1).ReadAsArray()[0, 0] == 20.0  # column 20 of the input
    assert json.loads(output.with_suffix(".source.json").read_text())["dem_file"] == str(dem_file)
    cropped = None

    written = output.stat().st_mtime_ns
    crop_dem(dem_file, (16.2, 48.1, 16.5, 48.3), output)
    assert output.stat().st_mtime_ns == written  # same DEM and bounds: reused


def test_crop_dem_refuses_a_dem_that_does_not_cover_the_footprint(tmp_path):
    dem_file = _write_dem(tmp_path / "dem.tif")
    with pytest.raises(ValueError, match="does not cover"):
        crop_dem(dem_file, (15.9, 48.1, 16.5, 48.3), tmp_path / "crop.tif")


def _write_egm96_grid(path, undulation_m):
    """A tiny grid in SNAP's ww15mgh_b.zip format: 0.25° spacing, constant undulation."""
    import zipfile

    south, north, west, east, spacing = 47.0, 49.0, 15.0, 17.0, 0.25
    rows, columns = int((north - south) / spacing) + 1, int((east - west) / spacing) + 1
    values = " ".join(f"{undulation_m:.3f}" for _ in range(rows * columns))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ww15mgh_b.grd", f"{south} {north} {west} {east} {spacing} {spacing}\n{values}\n")
    return path


def test_egm96_undulation_interpolates_bilinearly():
    from snap_stamps.dem_crop import egm96_undulation

    # 2 x 2 grid: north row 10/20, south row 30/40, 1° apart, north-west corner at 49 N, 16 E.
    grid = (49.0, 16.0, 1.0, np.array([[10.0, 20.0], [30.0, 40.0]]))
    undulation = egm96_undulation(np.array([16.0, 16.5, 17.0]), np.array([49.0, 48.5]), grid)
    np.testing.assert_allclose(undulation, [[10.0, 15.0, 20.0], [20.0, 25.0, 30.0]])


def test_crop_dem_converts_ellipsoid_to_geoid_heights_and_keeps_no_data(tmp_path):
    from osgeo import gdal

    dem_file = _write_dem(tmp_path / "dem.tif")
    dataset = gdal.Open(str(dem_file), gdal.GA_Update)
    band = dataset.GetRasterBand(1)
    data = band.ReadAsArray()
    data[25, 30] = -32768.0  # one no-data pixel inside the window (rows 20-39, columns 20-49)
    band.WriteArray(data)
    band = dataset = None
    grid = _write_egm96_grid(tmp_path / "ww15mgh_b.zip", 44.8)

    output = crop_dem(dem_file, (16.2, 48.1, 16.5, 48.3), tmp_path / "crop.tif", geoid_grid=grid)
    cropped = gdal.Open(str(output))  # keep the dataset: bands of a collected dataset are invalid
    values = cropped.GetRasterBand(1).ReadAsArray()
    assert values[0, 0] == pytest.approx(20.0 - 44.8, abs=1e-3)  # column 20 minus N
    assert values[25 - 20, 30 - 20] == -32768.0  # no-data stays no-data, the geoid is not subtracted
    assert (values == -32768.0).sum() == 1
    assert json.loads(output.with_suffix(".source.json").read_text())["ellipsoid_to_egm96"] is True


def test_coarse_copy_is_averaged(tmp_path):
    from osgeo import gdal

    dem_file = _write_dem(tmp_path / "dem.tif")  # 0.01° pixels
    output = crop_dem(dem_file, (16.2, 48.1, 16.6, 48.3), tmp_path / "coarse.tif", coarsest_pixel_deg=0.02)
    coarse = gdal.Open(str(output))
    assert coarse.GetGeoTransform()[1] == pytest.approx(0.02)
    assert coarse.GetRasterBand(1).ReadAsArray()[0, 0] == pytest.approx(20.5)  # mean of columns 20 and 21


def test_egm96_grid_is_copied_from_the_local_copy_without_a_download(tmp_path, monkeypatch):
    from snap_stamps import dem_crop

    (tmp_path / "image").mkdir()
    local_copy = _write_egm96_grid(tmp_path / "image" / "ww15mgh_b.zip", 44.8)
    monkeypatch.setenv(dem_crop.EGM96_GRID_COPY_ENV, str(local_copy))

    def no_download(*arguments, **keywords):
        raise AssertionError("the grid must not be downloaded")

    monkeypatch.setattr(dem_crop.urllib.request, "urlopen", no_download)
    grid_file = dem_crop.ensure_egm96_grid(tmp_path / "snap_userdir")
    assert grid_file == tmp_path / "snap_userdir" / dem_crop.EGM96_GRID_PATH
    assert grid_file.read_bytes() == local_copy.read_bytes()


def test_egm96_grid_copy_that_does_not_exist_raises(tmp_path, monkeypatch):
    from snap_stamps import dem_crop

    monkeypatch.setenv(dem_crop.EGM96_GRID_COPY_ENV, str(tmp_path / "missing.zip"))
    with pytest.raises(RuntimeError, match="does not exist"):
        dem_crop.ensure_egm96_grid(tmp_path / "snap_userdir")


def test_existing_egm96_grid_is_kept(tmp_path, monkeypatch):
    from snap_stamps import dem_crop

    grid_file = tmp_path / "snap_userdir" / dem_crop.EGM96_GRID_PATH
    grid_file.parent.mkdir(parents=True)
    _write_egm96_grid(grid_file, 44.8)
    monkeypatch.setenv(dem_crop.EGM96_GRID_COPY_ENV, str(tmp_path / "missing.zip"))
    assert dem_crop.ensure_egm96_grid(tmp_path / "snap_userdir") == grid_file
