"""Tests for the pystamps step helpers (pystamps itself is not run)."""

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
