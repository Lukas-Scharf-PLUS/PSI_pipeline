"""Tests for stamps_parts.py: splitting the merged StaMPS steps into parts and joining their results."""

import math

import numpy as np
import pytest

from snap_stamps.ps_geolocation import dem_error_m, look_angle_error, viewing_geometry
from snap_stamps.stamps_parts import (CANDIDATE_LONLAT_DTYPE, StampsPartsError, balanced_split, candidate_lonlat,
                                      check_unwrap_grid, join_part_results, local_xy_m, plan_parts,
                                      prepare_part_folders, read_plan, unwrap_grid_cells)

WAVELENGTH = 0.0555
HEADING_DEG = 349.8


def test_balanced_split_of_the_whole_vienna_columns():
    # PS candidates (thousands) of the 8 range columns of the first whole-Vienna run.
    sizes = [25, 94, 203, 318, 197, 135, 46, 22]
    assert balanced_split(sizes, 4) == [(0, 2), (3, 3), (4, 4), (5, 7)]
    assert balanced_split(sizes, 1) == [(0, 7)]
    with pytest.raises(StampsPartsError):
        balanced_split(sizes, 9)


# Columns of the test StaMPS folders are this many degrees of longitude wide (~7.4 km).
COLUMN_WIDTH_DEG = 0.1
# With this heading the local x/y axes are the across/along-track axes of step 6.
TRACK_ALIGNED_HEADING_DEG = 180.0
UNWRAP_PARAMETERS = {"unwrap_prefilter_flag": "y", "unwrap_grid_size": 200.0, "unwrap_gold_n_win": 32.0,
                     "heading": TRACK_ALIGNED_HEADING_DEG}


def _write_candidates(patch_dir, lon_first, lon_last, count, lat_first=48.0, lat_last=48.3):
    """Write ``pscands.1.ll`` with ``count`` candidates spread over a lon/lat box, as mt_prep_snap does."""
    lon = np.resize([lon_first, lon_last], count)
    lat = np.linspace(lat_first, lat_last, count)
    np.column_stack((lon, lat)).astype(CANDIDATE_LONLAT_DTYPE).tofile(patch_dir / "pscands.1.ll")


def _stamps_folder(tmp_path, columns=3, rows=2, candidates=(10, 30, 20)):
    """StaMPS folder with ``columns`` x ``rows`` patches (range columns of 100 samples) and root files."""
    stamps_dir = tmp_path / "stamps"
    number = 0
    for column in range(columns):
        for row in range(rows):
            number += 1
            patch = stamps_dir / f"PATCH_{number}"
            patch.mkdir(parents=True)
            first = column * 100 + 1
            (patch / "patch_noover.in").write_text(f"{first}\n{first + 99}\n{row * 50 + 1}\n{row * 50 + 50}\n")
            west = 16.0 + column * COLUMN_WIDTH_DEG
            _write_candidates(patch, west, west + COLUMN_WIDTH_DEG, candidates[column])
            (patch / "ph2.mat").write_bytes(b"patch result")
    (stamps_dir / "patch.list").write_text("".join(f"PATCH_{i}\n" for i in range(1, number + 1)))
    (stamps_dir / "parms.mat").write_bytes(b"parameters")
    (stamps_dir / "rslc").mkdir()
    return stamps_dir


def test_plan_groups_whole_range_columns(tmp_path):
    stamps_dir = _stamps_folder(tmp_path)

    plan = plan_parts(stamps_dir, 2)

    # Columns with 20, 60, 40 candidates (2 patches each): [20, 60] | [40] has the smaller maximum.
    assert [part["patches"] for part in plan] == [["PATCH_1", "PATCH_2", "PATCH_3", "PATCH_4"], ["PATCH_5", "PATCH_6"]]
    assert [part["range"] for part in plan] == [[1, 200], [201, 300]]
    assert [part["candidates"] for part in plan] == [80, 40]


def test_part_folders_link_to_the_patches_and_root_files(tmp_path):
    stamps_dir = _stamps_folder(tmp_path)
    plan = plan_parts(stamps_dir, 2)

    folders = prepare_part_folders(stamps_dir, plan, keep_results=False)
    prepare_part_folders(stamps_dir, plan, keep_results=True)  # again: same parts, nothing changes

    part_2 = folders[1]
    assert (part_2 / "patch.list").read_text() == "PATCH_5\nPATCH_6\n"
    assert (part_2 / "PATCH_5").is_symlink() and (part_2 / "PATCH_5" / "ph2.mat").read_bytes() == b"patch result"
    assert (part_2 / "parms.mat").read_bytes() == b"parameters" and (part_2 / "rslc").is_dir()
    assert not (part_2 / "PATCH_1").exists()
    assert read_plan(stamps_dir) == plan


def test_changed_parts_are_refused_when_results_are_kept_and_rebuilt_otherwise(tmp_path):
    stamps_dir = _stamps_folder(tmp_path)
    prepare_part_folders(stamps_dir, plan_parts(stamps_dir, 2), keep_results=False)
    new_plan = plan_parts(stamps_dir, 3)

    with pytest.raises(StampsPartsError):
        prepare_part_folders(stamps_dir, new_plan, keep_results=True)
    prepare_part_folders(stamps_dir, new_plan, keep_results=False)

    assert [path.name for path in sorted((stamps_dir / "parts").glob("part_*"))] == ["part_1", "part_2", "part_3"]
    # Removing the old part folders removed the links only, not the patches they pointed to.
    assert (stamps_dir / "PATCH_5" / "ph2.mat").read_bytes() == b"patch result"


def test_local_xy_is_metric():
    xy = local_xy_m(np.array([[16.0, 48.0], [16.0, 48.01], [16.01, 48.0]]))
    assert xy[1, 1] - xy[0, 1] == pytest.approx(1112, rel=0.01)  # 0.01 degree of latitude
    assert xy[2, 0] - xy[0, 0] == pytest.approx(1112 * math.cos(math.radians(48.0)), rel=0.01)


def test_unwrap_grid_cells_of_a_box_of_candidates(tmp_path):
    _write_candidates(tmp_path, 16.0, 16.1, 10)
    lonlat = candidate_lonlat(tmp_path)

    assert lonlat[1] == pytest.approx([16.1, 48.0 + 0.3 / 9], abs=1e-5)  # big-endian float32 read back
    # 0.1 degree of longitude at 48.15 degrees is 7.42 km: 37 cells of 200 m (along the track: 33 km).
    assert unwrap_grid_cells(lonlat, TRACK_ALIGNED_HEADING_DEG, 200.0) == 37


def test_unwrap_grid_cells_follow_the_track_of_an_ascending_strip():
    # A strip 4.1 km wide and 30 km long along the track of the whole-Vienna run (heading 349.8).
    theta = math.radians(180.0 - HEADING_DEG)
    across, along = np.meshgrid([-2050.0, 2050.0], np.linspace(-15000.0, 15000.0, 7))
    x = across * math.cos(theta) - along * math.sin(theta)
    y = across * math.sin(theta) + along * math.cos(theta)
    lat0 = 48.2
    lonlat = np.column_stack((16.4 + np.degrees(x.ravel() / (6_371_000.0 * math.cos(math.radians(lat0)))),
                              lat0 + np.degrees(y.ravel() / 6_371_000.0)))

    # Turned by the heading, as pystamps does it: 4.1 km = 20 cells (unturned it would be ~9 km).
    assert unwrap_grid_cells(lonlat, HEADING_DEG, 200.0) == 20


def test_unwrap_grid_check_stops_on_a_part_narrower_than_the_filter_window(tmp_path):
    stamps_dir = _stamps_folder(tmp_path)
    plan = plan_parts(stamps_dir, 2)  # part_2 is one column: 37 cells of 200 m

    check_unwrap_grid(stamps_dir, plan, UNWRAP_PARAMETERS)
    with pytest.raises(StampsPartsError, match="part_2"):
        check_unwrap_grid(stamps_dir, plan, {**UNWRAP_PARAMETERS, "unwrap_grid_size": 400.0})  # 18 cells
    check_unwrap_grid(stamps_dir, plan, {**UNWRAP_PARAMETERS, "unwrap_grid_size": 400.0, "unwrap_gold_n_win": 16.0})
    # Without the prefilter pystamps needs no window.
    check_unwrap_grid(stamps_dir, plan, {**UNWRAP_PARAMETERS, "unwrap_grid_size": 400.0,
                                         "unwrap_prefilter_flag": "n"})


N_DATES = 6
MASTER_IX = 3  # 1-based


def _truth(n_azimuth=20, n_range=200):
    """True phase, DEM error and velocity of every pixel of a 20 x 200 pixel image."""
    azimuth, range_sample = np.meshgrid(np.arange(n_azimuth), np.arange(n_range), indexing="ij")
    azimuth, range_sample = azimuth.ravel(), range_sample.ravel()
    rng = np.random.default_rng(3)
    phase = rng.normal(0, 1, (azimuth.size, N_DATES))
    phase[:, MASTER_IX - 1] = 0.0
    return {"azimuth": azimuth, "range": range_sample, "phase": phase,
            "dem_error": rng.normal(0, 5, azimuth.size), "velocity": rng.normal(0, 1e-4, azimuth.size)}


def _part_results(truth, keep, mean_range, phase_offset, dem_offset, velocity_offset):
    """pystamps-like results of one part: the pixels ``keep`` with its own references (offsets)."""
    n_ps = int(keep.sum())
    geometry = viewing_geometry(mean_range, math.radians(35.0), HEADING_DEG)
    return {
        "n_ps": n_ps,
        "ij": np.column_stack((np.arange(1, n_ps + 1), truth["azimuth"][keep], truth["range"][keep])),
        "phase": (truth["phase"][keep] + phase_offset).astype(np.float32),
        "lonlat": np.column_stack((16.3 + truth["range"][keep] * 1e-4, 48.2 + truth["azimuth"][keep] * 1e-4)),
        "height": np.full(n_ps, 200.0),
        "coherence": np.ones(n_ps),
        "k_ps_uw": look_angle_error(truth["dem_error"][keep] + dem_offset, WAVELENGTH, geometry),
        "mean_v": np.column_stack((np.zeros(n_ps), truth["velocity"][keep] + velocity_offset)),
        "mean_range": mean_range, "mean_incidence": math.radians(35.0), "heading": HEADING_DEG,
        "wavelength": WAVELENGTH, "days": np.arange(N_DATES) * 12.0, "master_ix": MASTER_IX, "parameters": {},
    }


PLAN = [{"name": "part_1", "patches": ["PATCH_1"], "range": [1, 100], "candidates": 0},
        {"name": "part_2", "patches": ["PATCH_2"], "range": [101, 200], "candidates": 0}]


def test_join_aligns_the_second_part_and_keeps_shared_pixels_once():
    truth = _truth()
    # Part 1: own range samples 0-99 plus a 10-sample strip of part 2; part 2 the other way round.
    part_1 = _part_results(truth, truth["range"] < 110, 840_000.0, 0.0, 0.0, 0.0)
    offsets = np.array([0.7, -1.2, 0.0, 2.5, 0.3, -0.4])  # zero at the reference date
    part_2 = _part_results(truth, truth["range"] >= 90, 850_000.0, offsets, 1.5, 2e-4)

    joined = join_part_results([part_1, part_2], PLAN)

    assert joined["n_ps"] == truth["azimuth"].size  # every pixel once
    order = np.lexsort((joined["ij"][:, 2], joined["ij"][:, 1]))
    np.testing.assert_allclose(joined["phase"][order], truth["phase"], atol=1e-5)
    np.testing.assert_allclose(joined["mean_v"][order, 1], truth["velocity"], atol=1e-9)
    # The export converts k_ps_uw with the joined mean geometry: that gives the aligned DEM error.
    geometry = viewing_geometry(joined["mean_range"], joined["mean_incidence"], HEADING_DEG)
    np.testing.assert_allclose(dem_error_m(joined["k_ps_uw"], WAVELENGTH, geometry)[order], truth["dem_error"],
                               atol=1e-6)
    assert joined["xy"].shape == (joined["n_ps"], 2)


def test_join_refuses_parts_that_share_too_few_ps():
    truth = _truth()
    part_1 = _part_results(truth, truth["range"] < 100, 840_000.0, 0.0, 0.0, 0.0)
    part_2 = _part_results(truth, truth["range"] >= 98, 840_000.0, 0.0, 0.0, 0.0)  # 2 x 20 = 40 shared

    with pytest.raises(StampsPartsError):
        join_part_results([part_1, part_2], PLAN)
