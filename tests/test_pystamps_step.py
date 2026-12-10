"""Tests for the pystamps step helpers (pystamps itself is not run)."""

import pytest

from snap_stamps.pystamps_step import remove_step_markers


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


def test_memory_limit_default_is_three_quarters_of_the_ram():
    from types import SimpleNamespace

    from snap_stamps.pystamps_step import BYTES_PER_GB, memory_limit_bytes, total_memory_bytes

    assert memory_limit_bytes(SimpleNamespace(memory_limit_gb=None)) == int(0.75 * total_memory_bytes())
    assert memory_limit_bytes(SimpleNamespace(memory_limit_gb=12)) == 12 * BYTES_PER_GB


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
