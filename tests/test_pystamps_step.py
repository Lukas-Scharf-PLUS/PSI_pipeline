"""Tests for the pystamps step helpers (pystamps itself is not run)."""

import os

import numpy as np
import pytest

from snap_stamps.pystamps_step import remove_step_markers
from snap_stamps.stamps_parts import CANDIDATE_LONLAT_DTYPE, StampsPartsError


def _touch(path):
    """Create an empty file (and its folder)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_remove_step_markers_from_step_6(tmp_path):
    """Steps 6-8 are recomputed: their marker files go, earlier results stay."""
    kept = [_touch(tmp_path / "PATCH_1" / "ps1.mat"), _touch(tmp_path / "PATCH_1" / "weed1.mat"),
            _touch(tmp_path / "ifgstd2.mat"), _touch(tmp_path / "ps2.mat")]
    removed = [_touch(tmp_path / "phuw2.mat"), _touch(tmp_path / "scla2.mat"),
               _touch(tmp_path / "uw_space_time.mat")]

    assert sorted(remove_step_markers(tmp_path, 6)) == sorted(removed)
    assert all(path.exists() for path in kept)
    assert not any(path.exists() for path in removed)


def test_remove_step_markers_from_step_1_covers_all_patches(tmp_path):
    """From step 1 on, the patch markers of every patch are removed as well."""
    markers = [_touch(tmp_path / patch / "ps1.mat") for patch in ("PATCH_1", "PATCH_2")]
    markers.append(_touch(tmp_path / "PATCH_2" / "select1.mat"))
    data_file = _touch(tmp_path / "PATCH_1" / "pscands.1.ij")  # mt_prep_snap output, never removed

    assert len(remove_step_markers(tmp_path, 1)) == 3
    assert not any(path.exists() for path in markers)
    assert data_file.exists()


def test_memory_limit_default_is_three_quarters_of_the_usable_memory():
    from types import SimpleNamespace

    from snap_stamps.pystamps_step import BYTES_PER_GB, memory_limit_bytes, usable_memory_bytes

    assert memory_limit_bytes(SimpleNamespace(memory_limit_gb=None)) == int(0.75 * usable_memory_bytes())
    assert memory_limit_bytes(SimpleNamespace(memory_limit_gb=12)) == 12 * BYTES_PER_GB


def test_container_memory_limit_is_read_from_cgroup_v2_then_v1(tmp_path):
    from snap_stamps.pystamps_step import container_memory_limit_bytes

    cgroup_v2 = tmp_path / "memory.max"
    cgroup_v1 = tmp_path / "memory.limit_in_bytes"
    cgroup_v1.write_text("21474836480\n")
    assert container_memory_limit_bytes((cgroup_v2, cgroup_v1)) == 21474836480  # only v1 exists
    cgroup_v2.write_text("42949672960\n")
    assert container_memory_limit_bytes((cgroup_v2, cgroup_v1)) == 42949672960  # v2 comes first
    cgroup_v2.write_text("max\n")
    assert container_memory_limit_bytes((cgroup_v2, cgroup_v1)) is None         # no limit
    assert container_memory_limit_bytes((tmp_path / "missing",)) is None       # not in a container


def test_usable_memory_is_the_container_limit_when_it_is_below_the_ram(monkeypatch):
    from snap_stamps import pystamps_step

    ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    monkeypatch.setattr(pystamps_step, "container_memory_limit_bytes", lambda: ram // 4)
    assert pystamps_step.usable_memory_bytes() == ram // 4
    # cgroup v1 without a limit reports a number far above the RAM: the RAM counts.
    monkeypatch.setattr(pystamps_step, "container_memory_limit_bytes", lambda: 2 ** 63 - 4096)
    assert pystamps_step.usable_memory_bytes() == ram
    monkeypatch.setattr(pystamps_step, "container_memory_limit_bytes", lambda: None)
    assert pystamps_step.usable_memory_bytes() == ram


def test_out_of_memory_is_recognised_in_the_log(tmp_path):
    from snap_stamps.pystamps_step import ran_out_of_memory

    log = tmp_path / "pystamps.log"
    log.write_text("Stage 4 ...\nmemory allocation of 736368256 bytes failed\n")
    assert ran_out_of_memory(log)
    log.write_text("Stage 6 failed: Minimum resampled grid dimension (21) is smaller than prefilter window\n")
    assert not ran_out_of_memory(log)
    assert not ran_out_of_memory(tmp_path / "missing.log")


def test_pystamps_config_sets_patches_at_once_and_keeps_kernel_threads(tmp_path):
    """pystamps' cpu_workers = patches at once; step 2 keeps its threads (pystamps would use cpu_workers)."""
    import os

    import yaml

    from snap_stamps.pystamps_step import write_pystamps_config

    runtime = yaml.safe_load(write_pystamps_config(tmp_path / "cfg.yaml", "native", 0, 1).read_text())["runtime"]
    assert runtime["cpu_workers"] == 1
    assert runtime["stage2_native_threads"] == max(1, os.cpu_count() or 1)
    assert runtime["backend"] == "auto"  # 'threads' would switch steps 3-4 to the Python kernels
    assert runtime["kernel_backend_overrides"]["stage4_edge_stats"] == "native"

    runtime = yaml.safe_load(write_pystamps_config(tmp_path / "cfg.yaml", "native", 4, 3).read_text())["runtime"]
    assert runtime["cpu_workers"] == 3 and runtime["stage2_native_threads"] == 4


@pytest.mark.parametrize("start, end, parallel, expected", [
    (1, 8, 4, [(1, 2, 1), (3, 3, 4), (4, 8, 1)]),   # only step 3 runs patches in parallel
    (4, 8, 4, [(4, 8, 1)]),                          # restart after step 3: one group
    (1, 8, 1, [(1, 8, 1)]),                          # no parallel patches: one pystamps call
    (3, 3, 2, [(3, 3, 2)]),
])
def test_step_groups(start, end, parallel, expected):
    from snap_stamps.pystamps_step import step_groups

    assert step_groups(start, end, parallel) == expected


def test_patches_to_compute_lists_patches_without_the_step_result(tmp_path):
    from snap_stamps.pystamps_step import patches_to_compute

    _touch(tmp_path / "PATCH_1" / "select1.mat")
    _touch(tmp_path / "PATCH_2" / "pm1.mat")

    assert patches_to_compute(tmp_path, 3) == [tmp_path / "PATCH_2"]
    assert patches_to_compute(tmp_path, 4) == [tmp_path / "PATCH_1", tmp_path / "PATCH_2"]
    # Steps 6-8 have no result file per patch: every patch counts.
    assert len(patches_to_compute(tmp_path, 6)) == 2


def _stamps_folder_after_step_3_failed(tmp_path):
    """StaMPS folder of a run that stopped in step 3: PATCH_1/2 are selected, PATCH_3 is not."""
    for patch in ("PATCH_1", "PATCH_2", "PATCH_3"):
        _touch(tmp_path / patch / "ps1.mat")
        _touch(tmp_path / patch / "pm1.mat")
    for patch in ("PATCH_1", "PATCH_2"):
        _touch(tmp_path / patch / "select1.mat")
    return tmp_path


# StaMPS parameters that the check of the unwrapping grid reads (heading 180: x/y are across/along track).
UNWRAP_PARAMETERS = {"unwrap_prefilter_flag": "y", "unwrap_grid_size": 200.0, "unwrap_gold_n_win": 32.0,
                     "heading": 180.0}


def _run_pystamps_without_pystamps(monkeypatch, stamps_dir, resume, merge_parts=1, start_step=1,
                                   with_folders=False, parameters=None):
    """Run run_pystamps with pystamps replaced; return the (first, last, patches at once) of each call.

    With ``with_folders`` the calls are (folder name, first, last, patches at once).
    ``parameters`` are the StaMPS parameters "written" (default UNWRAP_PARAMETERS).
    """
    from types import SimpleNamespace

    from snap_stamps import pystamps_step

    calls = []

    def fake_step_group(config, first, last, patches_at_once, env, dataset_dir=None):
        folder = (dataset_dir or config.stamps_dir).name
        calls.append((folder, first, last, patches_at_once) if with_folders else (first, last, patches_at_once))

    monkeypatch.setattr(pystamps_step, "write_stamps_parameters", lambda config: parameters or UNWRAP_PARAMETERS)
    monkeypatch.setattr(pystamps_step, "pystamps_environment", lambda config: {})
    monkeypatch.setattr(pystamps_step, "run_step_group", fake_step_group)
    config = SimpleNamespace(stamps_dir=stamps_dir,
                             pystamps=SimpleNamespace(start_step=start_step, end_step=8, parallel_patches=4,
                                                      merge_parts=merge_parts))
    pystamps_step.run_pystamps(config, resume=resume)
    return calls


def test_resume_keeps_finished_patches_and_gives_the_rest_the_whole_memory(tmp_path, monkeypatch):
    stamps_dir = _stamps_folder_after_step_3_failed(tmp_path)

    calls = _run_pystamps_without_pystamps(monkeypatch, stamps_dir, resume=True)

    assert (stamps_dir / "PATCH_1" / "select1.mat").exists()
    # Only PATCH_3 still needs step 3, so it runs alone, with the whole memory limit.
    assert calls == [(1, 2, 1), (3, 3, 1), (4, 8, 1)]


def test_without_resume_all_patches_are_recomputed(tmp_path, monkeypatch):
    stamps_dir = _stamps_folder_after_step_3_failed(tmp_path)

    calls = _run_pystamps_without_pystamps(monkeypatch, stamps_dir, resume=False)

    assert not (stamps_dir / "PATCH_1" / "select1.mat").exists()
    assert calls == [(1, 2, 1), (3, 3, 3), (4, 8, 1)]  # 3 patches: no more than 3 at once


def _stamps_folder_with_columns(tmp_path, candidates_per_column):
    """StaMPS folder after step 4 with one patch per range column (patch_noover.in, pscands.1.ll).

    Every column is 0.1 degree of longitude wide (~7.4 km, 37 cells of 200 m) and 0.3 degree long.
    """
    for number, candidates in enumerate(candidates_per_column, start=1):
        patch = tmp_path / "stamps" / f"PATCH_{number}"
        first = (number - 1) * 100 + 1
        _touch(patch / "patch_noover.in").write_text(f"{first}\n{first + 99}\n1\n50\n")
        west = 16.0 + (number - 1) * 0.1
        lonlat = np.column_stack((np.resize([west, west + 0.1], candidates), np.linspace(48.0, 48.3, candidates)))
        lonlat.astype(CANDIDATE_LONLAT_DTYPE).tofile(patch / "pscands.1.ll")
        _touch(patch / "weed1.mat")
    _touch(tmp_path / "stamps" / "parms.mat")
    return tmp_path / "stamps"


def test_merge_parts_run_patch_steps_on_the_folder_and_steps_5_to_8_per_part(tmp_path, monkeypatch):
    stamps_dir = _stamps_folder_with_columns(tmp_path, [10, 30, 20])

    calls = _run_pystamps_without_pystamps(monkeypatch, stamps_dir, resume=True, merge_parts=2, with_folders=True)

    assert calls == [("stamps", 1, 2, 1), ("stamps", 3, 3, 3), ("stamps", 4, 4, 1),
                     ("part_1", 5, 8, 1), ("part_2", 5, 8, 1)]
    assert (stamps_dir / "parts" / "part_2" / "patch.list").read_text() == "PATCH_3\n"


def test_merge_parts_stop_before_any_step_if_a_part_is_too_narrow_for_step_6(tmp_path, monkeypatch):
    stamps_dir = _stamps_folder_with_columns(tmp_path, [10, 30, 20])
    coarse_grid = {**UNWRAP_PARAMETERS, "unwrap_grid_size": 400.0}  # one column: 18 cells < 32

    with pytest.raises(StampsPartsError, match="unwrap_gold_n_win"):
        _run_pystamps_without_pystamps(monkeypatch, stamps_dir, resume=True, merge_parts=2, parameters=coarse_grid)
    calls = _run_pystamps_without_pystamps(monkeypatch, stamps_dir, resume=True, merge_parts=2, start_step=7,
                                           parameters=coarse_grid)

    assert calls == [(7, 8, 1), (7, 8, 1)]  # steps 7-8 do not unwrap: no check


def test_merge_parts_rerun_from_step_6_runs_only_the_parts(tmp_path, monkeypatch):
    stamps_dir = _stamps_folder_with_columns(tmp_path, [10, 30, 20])
    _run_pystamps_without_pystamps(monkeypatch, stamps_dir, resume=True, merge_parts=2)
    unwrapped = _touch(stamps_dir / "parts" / "part_1" / "phuw2.mat")
    merged = _touch(stamps_dir / "parts" / "part_1" / "ifgstd2.mat")

    calls = _run_pystamps_without_pystamps(monkeypatch, stamps_dir, resume=False, merge_parts=2, start_step=6,
                                           with_folders=True)

    assert calls == [("part_1", 6, 8, 1), ("part_2", 6, 8, 1)]
    assert not unwrapped.exists() and merged.exists()  # step 6 is recomputed, step 5 kept
