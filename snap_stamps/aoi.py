"""Area of interest (AOI): bounding box from the config, buffered, as WKT polygon.

The AOI is used twice: SNAP cuts the coregistered stack to it (Subset) before
the StaMPS export, and the EGMS comparison only uses points inside it.
"""

import math

# Mean Earth radius (m), only used to turn the buffer in metres into degrees.
EARTH_RADIUS_M = 6_371_000.0


def aoi_bbox(aoi_config):
    """Return the AOI bounding box ``(south, north, west, east)`` in degrees, without buffer.

    Uses ``aoi.file`` (any vector file geopandas can read) if given, otherwise ``aoi.bbox``.

    Raises
    ------
    ValueError
        If neither a bbox nor a file is configured.
    """
    if aoi_config.file is not None:
        import geopandas  # only needed for AOI files

        west, south, east, north = geopandas.read_file(aoi_config.file).to_crs(4326).total_bounds
        return float(south), float(north), float(west), float(east)
    if aoi_config.bbox is None:
        raise ValueError("No AOI: set aoi.bbox or aoi.file")
    south, north, west, east = (float(value) for value in aoi_config.bbox)
    return south, north, west, east


def buffered_bbox(aoi_config):
    """Return the AOI bounding box extended by ``aoi.buffer_m`` on all sides (degrees)."""
    south, north, west, east = aoi_bbox(aoi_config)
    buffer_lat = math.degrees(aoi_config.buffer_m / EARTH_RADIUS_M)
    # A degree of longitude gets shorter towards the poles.
    centre_lat = math.radians((south + north) / 2)
    buffer_lon = buffer_lat / max(math.cos(centre_lat), 1e-6)
    return south - buffer_lat, north + buffer_lat, west - buffer_lon, east + buffer_lon


def bbox_to_wkt(south, north, west, east):
    """Return a lon/lat bounding box as closed WKT polygon (x = longitude, y = latitude)."""
    corners = [(west, south), (east, south), (east, north), (west, north), (west, south)]
    return "POLYGON((" + ", ".join(f"{lon:.7f} {lat:.7f}" for lon, lat in corners) + "))"


def buffered_aoi_wkt(aoi_config):
    """Return the buffered AOI as WKT polygon, ready for SNAP's Subset (geoRegion)."""
    return bbox_to_wkt(*buffered_bbox(aoi_config))
