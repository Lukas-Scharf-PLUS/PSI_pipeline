"""Compare step: velocities of this pipeline against EGMS.

Uses the same method as the ADUCAT validation (and ``InSAR_pipeline_new``,
``psi_pipeline/validation.py``), so the numbers are comparable with the other
pipelines:

1. points inside the AOI (without buffer), metric coordinates in EPSG:31256 (MGI / Austria GK East),
2. a grid of 40 m cells; cell value = mean velocity of the points in the cell,
3. alignment: each dataset minus its median over the *commonly stable* cells
   (cells where both datasets have >= ``stable_min_points`` points and are within
   ±``stable_tolerance_mm_yr`` of their own offset; iterated until the offsets converge).
   Needed because both products are relative to different reference points.
4. metrics of the difference (ours − EGMS) on the common cells: bias, median,
   MAE, RMSE, std, NMAD, share within ±2 mm/yr, Pearson r, Spearman ρ.

Output: ``results/egms_comparison.json`` and ``results/egms_comparison.png``.
"""

import json
import logging

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pyproj
import shapely

from .aoi import aoi_bbox, bbox_to_wkt
from .ps_export import POINTS_FILE_NAME

logger = logging.getLogger(__name__)

METRIC_CRS = "EPSG:31256"
WITHIN_MM_YR = 2.0
POINTS_PER_CELL_LEVELS = (1, 2, 5, 10)


def nmad(values):
    """Normalised median absolute deviation 1.4826 · median(|d − median(d)|), robust spread."""
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if values.size == 0:
        return float("nan")
    return float(1.4826 * np.median(np.abs(values - np.median(values))))


def difference_metrics(reference, other, within=WITHIN_MM_YR):
    """Agreement of two matched samples; difference = other − reference."""
    frame = pd.concat({"a": pd.Series(reference, dtype=float), "b": pd.Series(other, dtype=float)},
                      axis=1).dropna()
    difference = frame["b"] - frame["a"]
    if frame.empty:
        return {"N": 0}
    return {
        "N": int(len(frame)),
        "bias": float(difference.mean()),
        "median_diff": float(difference.median()),
        "MAE": float(difference.abs().mean()),
        "RMSE": float(np.sqrt((difference ** 2).mean())),
        "std_diff": float(difference.std()),
        "NMAD": nmad(difference),
        f"within_{within:g}_percent": float(100 * (difference.abs() <= within).mean()),
        "pearson_r": float(frame["a"].corr(frame["b"])),
        "spearman_rho": float(frame["a"].corr(frame["b"], method="spearman")),
    }


class Grid:
    """Regular grid of square cells over a metric polygon (cells whose centre is inside it)."""

    def __init__(self, polygon_metric, size):
        x0, y0, x1, y1 = polygon_metric.bounds
        self.x0, self.y1, self.size = x0, y1, size
        self.nx, self.ny = int(np.ceil((x1 - x0) / size)), int(np.ceil((y1 - y0) / size))
        centre_x, centre_y = np.meshgrid(x0 + (np.arange(self.nx) + 0.5) * size,
                                         y1 - (np.arange(self.ny) + 0.5) * size)
        self.in_area = shapely.contains_xy(polygon_metric, centre_x.ravel(), centre_y.ravel())

    def cell_index(self, x, y):
        """Cell id (row * nx + col) of metric coordinates; -1 outside the area."""
        col = np.floor((np.asarray(x, dtype=float) - self.x0) / self.size).astype(np.int64)
        row = np.floor((self.y1 - np.asarray(y, dtype=float)) / self.size).astype(np.int64)
        cell = np.where((col >= 0) & (col < self.nx) & (row >= 0) & (row < self.ny), row * self.nx + col, -1)
        inside = cell >= 0
        cell[inside] = np.where(self.in_area[cell[inside]], cell[inside], -1)
        return cell

    def aggregate(self, points):
        """Mean velocity and point count per cell (index = cell id)."""
        cell = self.cell_index(points["x"], points["y"])
        inside = cell >= 0
        return (points.loc[inside].groupby(cell[inside])["velocity"].agg(["mean", "size"])
                .rename(columns={"size": "count"}))


def stable_offsets(values, tolerance, max_iterations=50, convergence=1e-3):
    """Per-dataset offsets (median) over the cells that are stable in all datasets.

    Returns
    -------
    tuple[pandas.Series, pandas.Index, int]
        Offsets per dataset, the stable cells, the number of iterations.

    Raises
    ------
    ValueError
        If there are no common cells.
    """
    if values.empty:
        raise ValueError("No common cells with enough points for the alignment")
    offsets = values.median()
    stable = values.index
    for iteration in range(1, max_iterations + 1):
        stable_mask = (values - offsets).abs().le(tolerance).all(axis=1)
        new_offsets = values[stable_mask].median()
        change = (new_offsets - offsets).abs().max()
        offsets, stable = new_offsets, values.index[stable_mask]
        if change < convergence:
            break
    return offsets, stable, iteration


def to_metric(lon, lat):
    """lon/lat (degrees) -> EPSG:31256 x, y (metres)."""
    transformer = pyproj.Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True)
    return transformer.transform(np.asarray(lon), np.asarray(lat))


def _inside(table, polygon):
    """Rows of ``table`` (lon/lat columns) inside ``polygon``, with metric x/y added."""
    inside = shapely.contains_xy(polygon, table["lon"].to_numpy(), table["lat"].to_numpy())
    table = table.loc[inside].reset_index(drop=True)
    table["x"], table["y"] = to_metric(table["lon"], table["lat"])
    return table


def read_egms(path, velocity_column, polygon):
    """EGMS points inside ``polygon`` with lon, lat, x, y and velocity (mm/yr)."""
    table = pq.read_table(path, columns=["geometry", velocity_column]).to_pandas()
    geometry = shapely.from_wkb(table.pop("geometry").to_numpy())
    table["lon"], table["lat"] = shapely.get_x(geometry), shapely.get_y(geometry)
    table = table.rename(columns={velocity_column: "velocity"})
    return _inside(table, polygon)


def read_our_points(path, polygon):
    """Our exported PS inside ``polygon`` with lon, lat, x, y and velocity (mm/yr)."""
    table = pq.read_table(path, columns=["lon", "lat", "velocity_mm_yr"]).to_pandas()
    return _inside(table.rename(columns={"velocity_mm_yr": "velocity"}), polygon)


def compare_velocities(ours, egms, grid, tolerance, stable_min_points):
    """Cell statistics, stable-cell alignment and metrics (ours − EGMS); returns (result dict, cell table)."""
    cells = {"ours": grid.aggregate(ours), "egms": grid.aggregate(egms)}
    common = pd.concat({name: frame.loc[frame["count"] >= stable_min_points, "mean"]
                        for name, frame in cells.items()}, axis=1, join="inner").dropna()
    offsets, stable, iterations = stable_offsets(common, tolerance)
    pair = pd.concat({"egms": cells["egms"]["mean"], "ours": cells["ours"]["mean"]}, axis=1, join="inner").dropna()
    fewest_points = np.minimum(cells["egms"].loc[pair.index, "count"], cells["ours"].loc[pair.index, "count"])
    aligned = pd.DataFrame({"egms": pair["egms"] - offsets["egms"], "ours": pair["ours"] - offsets["ours"],
                            "points": fewest_points})
    result = {
        "points": {"ours": int(len(ours)), "egms": int(len(egms))},
        "cells": {name: int(len(frame)) for name, frame in cells.items()},
        "common_cells": int(len(pair)),
        "stable_cells": int(len(stable)),
        "alignment_iterations": int(iterations),
        "offsets_mm_yr": {name: float(value) for name, value in offsets.items()},
        "raw": difference_metrics(pair["egms"], pair["ours"]),
        "aligned": difference_metrics(aligned["egms"], aligned["ours"]),
        "aligned_by_points_per_cell": {
            f">= {level}": difference_metrics(aligned.loc[aligned["points"] >= level, "egms"],
                                              aligned.loc[aligned["points"] >= level, "ours"])
            for level in POINTS_PER_CELL_LEVELS
        },
    }
    return result, aligned


def plot_comparison(aligned, metrics, path):
    """Scatter plot (cells) and histogram of the differences; saved as PNG."""
    import matplotlib

    matplotlib.use("Agg")  # no display needed
    import matplotlib.pyplot as plt

    figure, (scatter_axis, histogram_axis) = plt.subplots(1, 2, figsize=(11, 4.8))
    limit = float(np.nanpercentile(np.abs(aligned[["egms", "ours"]].to_numpy()), 99.5)) + 1
    scatter_axis.scatter(aligned["egms"], aligned["ours"], s=4, alpha=0.4)
    scatter_axis.plot([-limit, limit], [-limit, limit], color="black", linewidth=0.8)
    scatter_axis.set(xlim=(-limit, limit), ylim=(-limit, limit), xlabel="EGMS velocity (mm/yr, aligned)",
                     ylabel="SNAP-StaMPS velocity (mm/yr, aligned)",
                     title=f"40 m cells, N = {metrics['N']}, r = {metrics['pearson_r']:.2f}")
    difference = aligned["ours"] - aligned["egms"]
    histogram_axis.hist(difference.clip(-10, 10), bins=80)
    histogram_axis.set(xlabel="SNAP-StaMPS − EGMS (mm/yr)", ylabel="cells",
                       title=f"RMSE {metrics['RMSE']:.2f}, NMAD {metrics['NMAD']:.2f} mm/yr")
    figure.tight_layout()
    figure.savefig(path, dpi=150)
    plt.close(figure)


def run_comparison(config):
    """Pipeline step 'compare': compare our velocities with EGMS (skipped without comparison.egms_file)."""
    settings = config.comparison
    if settings.egms_file is None:
        logger.info("No comparison.egms_file configured: comparison skipped")
        return
    polygon = shapely.from_wkt(bbox_to_wkt(*aoi_bbox(config.aoi)))
    ours = read_our_points(config.results_dir / POINTS_FILE_NAME, polygon)
    egms = read_egms(settings.egms_file, settings.velocity_column, polygon)
    x, y = to_metric(np.array(polygon.exterior.xy[0]), np.array(polygon.exterior.xy[1]))
    grid = Grid(shapely.Polygon(np.column_stack((x, y))), settings.grid_size_m)
    result, aligned = compare_velocities(ours, egms, grid, settings.stable_tolerance_mm_yr,
                                         settings.stable_min_points)
    result["settings"] = {"egms_file": str(settings.egms_file), "velocity_column": settings.velocity_column,
                          "grid_size_m": settings.grid_size_m, "metric_crs": METRIC_CRS,
                          "stable_tolerance_mm_yr": settings.stable_tolerance_mm_yr,
                          "stable_min_points": settings.stable_min_points}
    output = config.results_dir / "egms_comparison.json"
    output.write_text(json.dumps(result, indent=2) + "\n")
    plot_comparison(aligned, result["aligned"], config.results_dir / "egms_comparison.png")
    metrics = result["aligned"]
    logger.info("EGMS comparison (%d common 40 m cells): RMSE %.2f, NMAD %.2f mm/yr, r %.2f, %.0f%% within ±2 mm/yr"
                " -> %s", metrics["N"], metrics["RMSE"], metrics["NMAD"], metrics["pearson_r"],
                metrics[f"within_{WITHIN_MM_YR:g}_percent"], output)
