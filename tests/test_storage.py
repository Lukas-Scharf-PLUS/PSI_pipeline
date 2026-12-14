"""Tests for storage.py: the run-folder size limit."""

import pytest

from snap_stamps.storage import BYTES_PER_GB, StorageError, check_run_size


def test_check_run_size_without_limit_does_nothing(tmp_path):
    check_run_size(tmp_path, None, "the test")


def test_check_run_size_stops_above_the_limit(tmp_path):
    (tmp_path / "big.bin").write_bytes(b"x" * 2048)
    check_run_size(tmp_path, 4096 / BYTES_PER_GB, "the test")  # below the limit: fine
    with pytest.raises(StorageError, match="max_run_gb"):
        check_run_size(tmp_path, 1024 / BYTES_PER_GB, "the test")
