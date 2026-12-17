"""Run the merged StaMPS steps 5-8 in parts along range, and join their results.

Why: pystamps' step 5 merges all patches in one go and keeps about three copies
of all patch data in memory at once (loaded patches, selected rows, joined
arrays). For the ~1 million PS of the whole of Vienna that is about 24 GB, more
than the 23 GB of the test machine (README, "Known issues of the ESA tools").
With ``pystamps.merge_parts`` > 1 the patch steps 1-4 still run on the whole
StaMPS folder, but steps 5-8 run once per part, each with a fraction of the PS.
The default (1 part) is the normal single dataset.

Parts: the patches of ``mt_prep_snap`` form columns along range (patches with
the same range bounds) and rows along azimuth. The columns are grouped into
contiguous parts with about the same number of PS candidates. Every part is a
StaMPS folder of its own, ``<stamps>/parts/part_<k>``, with links to its patches
and to the files that steps 5-8 read, its own ``patch.list`` and its own results.
The plan of the parts is kept in ``<stamps>/parts/parts.json``.

Width: step 6 resamples the PS of a dataset on a grid of ``unwrap_grid_size`` m
and filters it with a window of ``unwrap_gold_n_win`` cells; pystamps (like
StaMPS) stops if the grid is smaller than the window. One range column of the
whole-Vienna run is only ~4.9 km wide (24 cells of 200 m), so before any part
runs, :func:`check_unwrap_grid` estimates every part's grid from its candidates
and stops with a clear message if a part is too narrow.

Overlap: neighbouring patches overlap by 50 pixels. pystamps' merge (like
StaMPS' ``ps_merge_patches``) keeps a PS of a patch's overlap if no other patch
of the dataset has that pixel. So every part also contains a strip of its
neighbour's area, and the same pixels are in both parts.

Joining (export): every part has its own references: the unwrapped phase of
every date, the DEM error and the velocity are all relative to the part. Part k
is aligned to the parts before it by the median difference over the shared
pixels: one offset per date for the phase, one for the DEM error and one for
the velocity. A shared pixel is then kept once, from the part whose own range
(without the overlap) contains it. The joined phase is processed like a single
dataset by the export (plane per interferogram, reference, atmosphere filter).
"""

import itertools
import json
import logging
import math
import os
import shutil
from pathlib import Path

import numpy as np

from .ps_geolocation import dem_error_m, look_angle_error, viewing_geometry

logger = logging.getLogger(__name__)

PARTS_FOLDER = "parts"
PLAN_FILE = "parts.json"
# Files of the StaMPS folder that pystamps' steps 5-8 read; every part links to them.
LINKED_FILES = ("parms.mat", "width.txt", "len.txt", "rsc.txt", "processor.txt", "rslc", "diff0")
# pscands.1.ll holds two float32 values (lon, lat) per PS candidate, big-endian
# as mt_prep_snap writes them.
BYTES_PER_CANDIDATE = 8
CANDIDATE_LONLAT_DTYPE = ">f4"
# Neighbouring parts must share at least this many PS to be aligned reliably.
MIN_SHARED_PS = 100
# Pixel keys: azimuth line * KEY_FACTOR + range sample (images are far narrower than this).
KEY_FACTOR = 1_000_000
EARTH_RADIUS_M = 6_371_000.0


class StampsPartsError(Exception):
    """The parts cannot be prepared or joined (e.g. they changed, or share too few PS)."""


def patch_folders(stamps_dir):
    """Return the patch folders of the StaMPS folder: from ``patch.list`` if it exists, else PATCH_*."""
    stamps_dir = Path(stamps_dir)
    patch_list = stamps_dir / "patch.list"
    if patch_list.exists():
        names = [line.strip() for line in patch_list.read_text().splitlines() if line.strip()]
        return [stamps_dir / name for name in names]
    return sorted(stamps_dir.glob("PATCH_*"), key=lambda path: int(path.name.split("_")[1]))


def candidate_count(patch_dir):
    """Return the number of PS candidates of a patch (from the size of ``pscands.1.ll``)."""
    return (Path(patch_dir) / "pscands.1.ll").stat().st_size // BYTES_PER_CANDIDATE


def candidate_lonlat(patch_dir):
    """Return the lon/lat (n x 2, degrees) of a patch's PS candidates from ``pscands.1.ll``."""
    values = np.fromfile(Path(patch_dir) / "pscands.1.ll", dtype=CANDIDATE_LONLAT_DTYPE)
    return values.reshape(-1, 2).astype(float)


def patch_range(patch_dir):
    """Return the range bounds (first, last sample, 1-based) of a patch without its overlap.

    ``patch_noover.in`` holds: first range sample, last range sample, first azimuth
    line, last azimuth line (as StaMPS' ``ps_merge_patches`` reads it).
    """
    values = [int(value) for value in (Path(patch_dir) / "patch_noover.in").read_text().split()]
    return values[0], values[1]


def range_columns(stamps_dir):
    """Group the patches into columns with the same range bounds, ordered by range.

    Returns
    -------
    list of dict
        ``{"range": [first, last], "patches": [names], "candidates": int}`` per column.
    """
    columns = {}
    for patch in patch_folders(stamps_dir):
        column = columns.setdefault(patch_range(patch), {"patches": [], "candidates": 0})
        column["patches"].append(patch.name)
        column["candidates"] += candidate_count(patch)
    return [{"range": list(bounds), **columns[bounds]} for bounds in sorted(columns)]


def balanced_split(sizes, n_parts):
    """Split ``sizes`` into ``n_parts`` contiguous groups with the smallest possible largest group.

    Returns
    -------
    list of (first, last)
        Index ranges (inclusive) into ``sizes``.

    Raises
    ------
    StampsPartsError
        If ``n_parts`` is below 1 or larger than the number of sizes.
    """
    if not 1 <= n_parts <= len(sizes):
        raise StampsPartsError(f"Cannot split {len(sizes)} patch columns into {n_parts} parts "
                               "(pystamps.merge_parts must be between 1 and the number of range patches)")
    best = None
    # Few columns (stamps.range_patches), so all positions of the cuts can be tried.
    for cuts in itertools.combinations(range(1, len(sizes)), n_parts - 1):
        bounds = [0, *cuts, len(sizes)]
        groups = [(bounds[i], bounds[i + 1] - 1) for i in range(n_parts)]
        largest = max(sum(sizes[first:last + 1]) for first, last in groups)
        if best is None or largest < best[0]:
            best = (largest, groups)
    return best[1]


def plan_parts(stamps_dir, n_parts):
    """Return the parts for ``n_parts``: contiguous range columns with about equal candidates.

    Returns
    -------
    list of dict
        ``{"name", "patches", "range", "candidates"}`` per part; ``range`` is the part's
        own range (1-based, without the overlap).
    """
    columns = range_columns(stamps_dir)
    groups = balanced_split([column["candidates"] for column in columns], n_parts)
    plan = []
    for number, (first, last) in enumerate(groups, start=1):
        members = columns[first:last + 1]
        plan.append({
            "name": f"part_{number}",
            "patches": [name for column in members for name in column["patches"]],
            "range": [members[0]["range"][0], members[-1]["range"][1]],
            "candidates": sum(column["candidates"] for column in members),
        })
    return plan


def parts_dir(stamps_dir):
    """Return the folder of the parts: ``<stamps>/parts``."""
    return Path(stamps_dir) / PARTS_FOLDER


def part_folder(stamps_dir, part):
    """Return the StaMPS folder of one part of the plan."""
    return parts_dir(stamps_dir) / part["name"]


def read_plan(stamps_dir):
    """Return the plan written by :func:`prepare_part_folders`, or None if there is none."""
    plan_file = parts_dir(stamps_dir) / PLAN_FILE
    return json.loads(plan_file.read_text()) if plan_file.exists() else None


def _same_parts(plan_a, plan_b):
    """True if two plans have the same parts (names, patches and ranges; candidate counts aside)."""
    def key(plan):
        return [(part["name"], part["patches"], part["range"]) for part in plan]
    return key(plan_a) == key(plan_b)


def _link(target, link):
    """Create the relative symbolic link ``link`` -> ``target`` (replace a link that points elsewhere)."""
    relative_target = Path(os.path.relpath(target, link.parent))
    if link.is_symlink():
        if Path(os.readlink(link)) == relative_target:
            return
        link.unlink()
    elif link.exists():
        raise StampsPartsError(f"{link} exists and is not a link; delete the folder {link.parent}")
    link.symlink_to(relative_target)


def prepare_part_folders(stamps_dir, plan, keep_results):
    """Create (or update) the StaMPS folders of the parts and return them in plan order.

    Parameters
    ----------
    stamps_dir : Path
        The StaMPS folder with the patches.
    plan : list of dict
        Output of :func:`plan_parts`.
    keep_results : bool
        The results in the part folders are still needed (``--resume``, or steps
        after 5 are rerun). Then the parts must not have changed.

    Raises
    ------
    StampsPartsError
        If the parts changed although their results are to be kept.
    """
    stamps_dir = Path(stamps_dir)
    folder = parts_dir(stamps_dir)
    existing = read_plan(stamps_dir)
    if existing is not None and not _same_parts(existing, plan):
        if keep_results:
            raise StampsPartsError(
                f"The parts in {folder} were made for other patches or another pystamps.merge_parts; "
                "run the 'stamps' step from step 5 or earlier without --resume")
        # Only links and the parts' own results are inside; the links are removed, not followed.
        shutil.rmtree(folder)
    folders = []
    for part in plan:
        part_dir = part_folder(stamps_dir, part)
        part_dir.mkdir(parents=True, exist_ok=True)
        for name in LINKED_FILES:
            if (stamps_dir / name).exists():
                _link(stamps_dir / name, part_dir / name)
        for patch in part["patches"]:
            _link(stamps_dir / patch, part_dir / patch)
        (part_dir / "patch.list").write_text("".join(f"{patch}\n" for patch in part["patches"]))
        folders.append(part_dir)
    (folder / PLAN_FILE).write_text(json.dumps(plan, indent=2))
    return folders


def local_xy_m(lonlat):
    """Return metric coordinates (x east, y north, m) of lon/lat points around their centre.

    An equirectangular projection: over a city (tens of km) it differs from StaMPS'
    local coordinates by far less than the 100 m scale of the atmosphere filter,
    and a plane per interferogram stays a plane.
    """
    lonlat = np.asarray(lonlat, dtype=float)
    centre = (lonlat.min(axis=0) + lonlat.max(axis=0)) / 2
    x = np.radians(lonlat[:, 0] - centre[0]) * EARTH_RADIUS_M * math.cos(math.radians(centre[1]))
    y = np.radians(lonlat[:, 1] - centre[1]) * EARTH_RADIUS_M
    return np.column_stack((x, y))


def unwrap_grid_cells(lonlat, heading_deg, grid_size_m):
    """Return the shorter side (in cells) of pystamps' step-6 unwrapping grid for these points.

    pystamps (like StaMPS) turns the local coordinates by ``180 - heading`` so that
    the axes follow the satellite track, and uses ``ceil(extent / grid size) - 1``
    cells per side (about ``floor(extent / grid size)``). For a narrow part pystamps
    sometimes keeps the unturned coordinates, which are wider; the turned extent is
    the one to rely on.
    """
    xy = local_xy_m(lonlat)
    theta = math.radians(180.0 - heading_deg)
    across_track = xy[:, 0] * math.cos(theta) + xy[:, 1] * math.sin(theta)
    along_track = -xy[:, 0] * math.sin(theta) + xy[:, 1] * math.cos(theta)
    shorter_extent = min(np.ptp(across_track), np.ptp(along_track))
    return int(shorter_extent // grid_size_m)


def check_unwrap_grid(stamps_dir, plan, parameters):
    """Stop before steps 5-8 if a part is too small for the unwrapping filter of step 6.

    Parameters
    ----------
    stamps_dir : Path
        The StaMPS folder with the patches.
    plan : list of dict
        Output of :func:`plan_parts`.
    parameters : dict
        The StaMPS parameters of ``parms.mat`` (``unwrap_grid_size``,
        ``unwrap_gold_n_win``, ``unwrap_prefilter_flag``, ``heading``).

    Raises
    ------
    StampsPartsError
        If a part's grid has fewer cells than the filter window. pystamps would
        stop in step 6 of that part only, after the parts before it were done.
    """
    if str(parameters["unwrap_prefilter_flag"]).lower() != "y":
        return  # without the prefilter pystamps does not need the window
    grid_size = float(parameters["unwrap_grid_size"])
    window = float(parameters["unwrap_gold_n_win"])
    for part in plan:
        lonlat = np.concatenate([candidate_lonlat(Path(stamps_dir) / patch) for patch in part["patches"]])
        cells = unwrap_grid_cells(lonlat, float(parameters["heading"]), grid_size)
        logger.info("%s: unwrapping grid about %d cells of %g m on its shorter side (window %g)",
                    part["name"], cells, grid_size, window)
        if cells < window:
            raise StampsPartsError(
                f"{part['name']} ({', '.join(part['patches'])}) is only about {cells} cells of {grid_size:g} m "
                f"wide, smaller than the filter window of step 6 (unwrap_gold_n_win = {window:g} cells). "
                "Use fewer pystamps.merge_parts, or a smaller stamps.parameters.unwrap_gold_n_win or "
                "unwrap_grid_size (for all parts, so they are processed alike).")


def _part_values(results, part_index):
    """Return the per-PS values of one part's results that are joined (dict of arrays)."""
    geometry = viewing_geometry(results["mean_range"], results["mean_incidence"], results["heading"])
    ij = np.rint(np.asarray(results["ij"])[:, 1:3]).astype(np.int64)  # azimuth line, range sample (0-based)
    return {
        "key": ij[:, 0] * KEY_FACTOR + ij[:, 1],
        "range_sample": ij[:, 1],
        "phase": results["phase"],
        "lonlat": results["lonlat"],
        "height": results["height"],
        "coherence": results["coherence"],
        "dem_error_m": dem_error_m(results["k_ps_uw"], results["wavelength"], geometry),
        "mean_v": np.asarray(results["mean_v"], dtype=float)[:, :2].copy(),
        "part": np.full(results["n_ps"], part_index),
    }


def _select(values, keep):
    """Return the rows ``keep`` (index or mask) of every per-PS array in ``values``."""
    return {name: array[keep] for name, array in values.items()}


def _concatenate(first, second):
    """Join the per-PS arrays of two value dicts row-wise."""
    return {name: np.concatenate((first[name], second[name])) for name in first}


def _append_aligned(joined, part, part_range, name, wavelength):
    """Align ``part`` to the PS joined so far, add it, and keep every shared pixel once.

    Raises
    ------
    StampsPartsError
        If fewer than MIN_SHARED_PS pixels are shared.
    """
    _, joined_ix, part_ix = np.intersect1d(joined["key"], part["key"], assume_unique=True,
                                           return_indices=True)
    if joined_ix.size < MIN_SHARED_PS:
        raise StampsPartsError(f"{name} shares only {joined_ix.size} PS with the parts before it "
                               f"(at least {MIN_SHARED_PS} are needed to align it); use fewer pystamps.merge_parts")
    # The reference date is zero in every part, so its offset is zero as well.
    phase_offset = np.nanmedian(joined["phase"][joined_ix] - part["phase"][part_ix], axis=0)
    height_offset = np.nanmedian(joined["dem_error_m"][joined_ix] - part["dem_error_m"][part_ix])
    velocity_offset = np.nanmedian(joined["mean_v"][joined_ix, 1] - part["mean_v"][part_ix, 1])
    part["phase"] += phase_offset.astype(part["phase"].dtype)
    part["dem_error_m"] += height_offset
    part["mean_v"][:, 1] += velocity_offset

    residual = joined["phase"][joined_ix] - part["phase"][part_ix]
    mm_per_rad = wavelength / (4 * math.pi) * 1000.0
    logger.info("%s aligned on %d shared PS: velocity offset %.2f mm/yr, DEM error offset %.2f m, "
                "residual median %.2f mm RMS per PS", name, joined_ix.size,
                -velocity_offset * mm_per_rad * 365.25, height_offset,
                np.nanmedian(np.sqrt(np.nanmean(residual ** 2, axis=1))) * mm_per_rad)

    # A shared pixel is kept from the part whose own range contains it.
    first, last = part_range
    owned_by_part = (part["range_sample"][part_ix] >= first - 1) & (part["range_sample"][part_ix] <= last - 1)
    keep_joined = np.ones(len(joined["key"]), dtype=bool)
    keep_joined[joined_ix[owned_by_part]] = False
    keep_part = np.ones(len(part["key"]), dtype=bool)
    keep_part[part_ix[~owned_by_part]] = False
    return _concatenate(_select(joined, keep_joined), _select(part, keep_part))


def join_part_results(part_results, plan):
    """Join the pystamps results of the parts into one results dict for the export.

    Parameters
    ----------
    part_results : list of dict
        ``ps_export.load_ps_results`` of every part, in plan order (west to east in range).
    plan : list of dict
        The plan of the parts (:func:`read_plan`).

    Returns
    -------
    dict
        Same keys as ``load_ps_results``. ``xy`` are new local coordinates of all PS,
        ``mean_range``/``mean_incidence`` the PS-weighted means of the parts, and
        ``k_ps_uw`` is the aligned DEM error expressed in that mean geometry, so the
        export computes the same heights as the parts did.

    Raises
    ------
    StampsPartsError
        If the parts have different dates or share too few PS.
    """
    first = part_results[0]
    for part, results in zip(plan[1:], part_results[1:]):
        if not np.array_equal(results["days"], first["days"]) or results["master_ix"] != first["master_ix"]:
            raise StampsPartsError(f"{part['name']} has other dates than {plan[0]['name']}")
    joined = _part_values(first, 0)
    for index in range(1, len(part_results)):
        joined = _append_aligned(joined, _part_values(part_results[index], index), plan[index]["range"],
                                 plan[index]["name"], first["wavelength"])

    counts = np.bincount(joined["part"], minlength=len(part_results))
    mean_range = float(np.average([results["mean_range"] for results in part_results], weights=counts))
    mean_incidence = float(np.average([results["mean_incidence"] for results in part_results], weights=counts))
    geometry = viewing_geometry(mean_range, mean_incidence, first["heading"])
    logger.info("Joined %d parts: %s PS", len(part_results), " + ".join(str(count) for count in counts))
    return {
        **{name: first[name] for name in ("days", "master_ix", "wavelength", "heading", "parameters")},
        "n_ps": len(joined["key"]),
        "lonlat": joined["lonlat"],
        "xy": local_xy_m(joined["lonlat"]),
        "ij": np.column_stack((np.arange(1, len(joined["key"]) + 1), joined["key"] // KEY_FACTOR,
                               joined["key"] % KEY_FACTOR)),
        "phase": joined["phase"],
        "mean_v": joined["mean_v"],
        "coherence": joined["coherence"],
        "height": joined["height"],
        "k_ps_uw": look_angle_error(joined["dem_error_m"], first["wavelength"], geometry),
        "mean_range": mean_range,
        "mean_incidence": mean_incidence,
    }
