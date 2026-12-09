"""Tests for stamps_prep.py: completeness check of the SNAP export."""

import pytest

from snap_stamps.stamps_prep import StampsExportError, check_export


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
