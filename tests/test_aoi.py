"""Tests for aoi.py: buffer and WKT polygon."""

import shapely

from snap_stamps.aoi import buffered_aoi_wkt, buffered_bbox
from snap_stamps.config import AoiConfig


def test_buffer_of_500_m_is_about_0_0045_degrees_latitude():
    south, north, west, east = buffered_bbox(AoiConfig(bbox=[48.0, 48.1, 16.0, 16.1], buffer_m=500))
    assert abs((48.0 - south) - 0.0045) < 1e-4
    # A degree of longitude is shorter at 48 N, so the buffer in degrees is larger.
    assert (16.0 - west) > (48.0 - south)


def test_wkt_is_a_valid_lon_lat_polygon():
    polygon = shapely.from_wkt(buffered_aoi_wkt(AoiConfig(bbox=[48.0, 48.1, 16.0, 16.1], buffer_m=0)))
    assert polygon.is_valid
    assert polygon.bounds == (16.0, 48.0, 16.1, 48.1)
