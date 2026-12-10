"""Tests for shell.py: logging of external commands and the memory limit."""

import sys

import pytest

from snap_stamps.shell import CommandFailedError, run_command

GB = 1024 ** 3


def test_successful_command_is_logged(tmp_path):
    log = tmp_path / "logs" / "command.log"
    run_command([sys.executable, "-c", "print('hello')"], log_file=log)
    assert "hello" in log.read_text()


def test_failing_command_raises_and_points_to_log(tmp_path):
    log = tmp_path / "command.log"
    with pytest.raises(CommandFailedError, match="command.log"):
        run_command([sys.executable, "-c", "raise SystemExit(3)"], log_file=log)


def test_memory_limit_stops_a_too_large_allocation(tmp_path):
    """With a 1 GB limit, allocating 2 GB fails inside the command instead of using the memory."""
    log = tmp_path / "command.log"
    # Plain Python on purpose: numpy's OpenBLAS already reserves more address space at import.
    allocate_2_gb = "data = bytearray(2 * 1024**3); print(len(data))"
    with pytest.raises(CommandFailedError):
        run_command([sys.executable, "-c", allocate_2_gb], log_file=log, memory_limit_bytes=1 * GB)
    assert "MemoryError" in log.read_text()
