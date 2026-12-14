"""Tests for stamps_prep.py: completeness check of the SNAP export and deleting its images."""

import pytest

from snap_stamps.stamps_prep import (CANDIDATE_FILES, StampsExportError, check_export, delete_exported_images,
                                     images_were_deleted)


def _export(tmp_path, dates, reference, sizes=None):
    for folder in ("rslc", "diff0", "geo", "dem"):
        (tmp_path / folder).mkdir(exist_ok=True)
    for date in dates:
        width, length = (sizes or {}).get(date, (740, 520))
        (tmp_path / "rslc" / f"{date}.rslc").write_bytes(b"")
        (tmp_path / "rslc" / f"{date}.rslc.par").write_text(f"range_samples: {width}\nazimuth_lines: {length}\n")
        if date != reference:
            (tmp_path / "diff0" / f"{reference}_{date}.diff").write_bytes(b"")
    (tmp_path / "geo" / f"{reference}.lat").write_bytes(b"")
    (tmp_path / "geo" / f"{reference}_dem.rdc").write_bytes(b"")


def test_complete_export_returns_size(tmp_path):
    _export(tmp_path, ["20200106", "20200112", "20200118"], "20200112")
    assert check_export(tmp_path, "20200112", ["20200106", "20200118"]) == (740, 520)


def test_missing_date_is_reported(tmp_path):
    _export(tmp_path, ["20200106", "20200112"], "20200112")
    with pytest.raises(StampsExportError, match="20200118"):
        check_export(tmp_path, "20200112", ["20200106", "20200118"])


def test_different_sizes_are_reported(tmp_path):
    _export(tmp_path, ["20200106", "20200112"], "20200112", sizes={"20200106": (741, 520)})
    with pytest.raises(StampsExportError, match="different sizes"):
        check_export(tmp_path, "20200112", ["20200106"])


def _candidates(tmp_path, patches=("PATCH_1", "PATCH_2"), empty=()):
    for patch in patches:
        (tmp_path / patch).mkdir()
        for name in CANDIDATE_FILES:
            (tmp_path / patch / name).write_bytes(b"" if f"{patch}/{name}" in empty else b"data")


def test_delete_exported_images_keeps_par_base_geo_and_dem(tmp_path):
    _export(tmp_path, ["20200106", "20200112"], "20200112")
    (tmp_path / "rslc" / "20200106.rslc").write_bytes(b"12345678")
    (tmp_path / "diff0" / "20200112_20200106.base").write_text("baseline")
    (tmp_path / "dem" / "projected_dem.rslc").write_bytes(b"dem")
    _candidates(tmp_path)

    assert delete_exported_images(tmp_path) == 8
    assert sorted(path.name for path in (tmp_path / "rslc").iterdir()) == ["20200106.rslc.par", "20200112.rslc.par"]
    assert [path.name for path in (tmp_path / "diff0").iterdir()] == ["20200112_20200106.base"]
    assert (tmp_path / "dem" / "projected_dem.rslc").exists() and (tmp_path / "geo" / "20200112.lat").exists()
    assert images_were_deleted(tmp_path)


def test_delete_exported_images_refuses_without_complete_candidates(tmp_path):
    _export(tmp_path, ["20200106", "20200112"], "20200112")
    _candidates(tmp_path, empty={"PATCH_2/pscands.1.ph"})
    with pytest.raises(StampsExportError, match="PATCH_2/pscands.1.ph"):
        delete_exported_images(tmp_path)
    assert (tmp_path / "rslc" / "20200106.rslc").exists()


def test_delete_exported_images_refuses_without_patches(tmp_path):
    _export(tmp_path, ["20200106", "20200112"], "20200112")
    with pytest.raises(StampsExportError, match="no PATCH_"):
        delete_exported_images(tmp_path)


def test_check_export_explains_deleted_images(tmp_path):
    _export(tmp_path, ["20200106", "20200112"], "20200112")
    assert not images_were_deleted(tmp_path)
    _candidates(tmp_path)
    delete_exported_images(tmp_path)
    with pytest.raises(StampsExportError, match="snap/dates"):
        check_export(tmp_path, "20200112", ["20200106"])
