"""Disk usage tracking: a storage log for every step and a free-space guard.

SNAP writes large intermediate products (a coregistered burst pair is several
GB), so the pipeline checks the free space before it starts new work and writes
the size of the run folder and the free space to ``<work_dir>/logs/storage.csv``
after each step. That file shows afterwards how much each step needed.
"""

import csv
import datetime
import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

STORAGE_LOG_NAME = "storage.csv"
BYTES_PER_GB = 1024**3


class StorageError(RuntimeError):
    """Raised when there is not enough free disk space to continue safely."""


def free_bytes(path):
    """Return the free space (bytes) on the file system that holds ``path``.

    ``path`` does not need to exist yet: its nearest existing parent is used.
    """
    path = Path(path).resolve()
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def folder_size(path):
    """Return the total size (bytes) of all files below ``path``; 0 if it does not exist.

    Symbolic links are not followed, so linked input data (orbits) is not counted.
    """
    total = 0
    path = Path(path)
    if not path.exists():
        return 0
    for root, _directories, files in os.walk(path, followlinks=False):
        for name in files:
            file_path = Path(root) / name
            if not file_path.is_symlink():
                total += file_path.stat().st_size
    return total


def check_free_space(path, min_free_gb, purpose):
    """Stop with an error if less than ``min_free_gb`` GB are free at ``path``.

    Raises
    ------
    StorageError
        If the free space is below the limit. The message says what was about to start.
    """
    free_gb = free_bytes(path) / BYTES_PER_GB
    if free_gb < min_free_gb:
        raise StorageError(
            f"Only {free_gb:.1f} GB free at {path}, but at least {min_free_gb} GB are required "
            f"before {purpose} (config: storage.min_free_gb)."
        )


def check_run_size(work_dir, max_run_gb, purpose):
    """Stop with an error if the run folder is larger than ``max_run_gb`` GB (no check if None).

    The free space ``df`` reports is not always the real limit: on WSL the virtual
    disk can only grow as far as the Windows disk allows, which ``df`` cannot see.

    Raises
    ------
    StorageError
        If the run folder is larger than the limit. The message says what was about to start.
    """
    if max_run_gb is None:
        return
    used_gb = folder_size(work_dir) / BYTES_PER_GB
    if used_gb > max_run_gb:
        raise StorageError(
            f"The run folder {work_dir} holds {used_gb:.1f} GB, more than the limit of {max_run_gb} GB, "
            f"so {purpose} does not start (config: storage.max_run_gb)."
        )


def log_storage(work_dir, log_dir, label):
    """Append the run-folder size and free space after step ``label`` to the storage log.

    Returns
    -------
    tuple[float, float]
        Size of ``work_dir`` and free space, both in GB.
    """
    used_gb = folder_size(work_dir) / BYTES_PER_GB
    free_gb = free_bytes(work_dir) / BYTES_PER_GB
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / STORAGE_LOG_NAME
    new_file = not log_path.exists()
    with open(log_path, "a", newline="") as handle:
        writer = csv.writer(handle)
        if new_file:
            writer.writerow(["time", "after_step", "work_dir_gb", "free_disk_gb"])
        writer.writerow([datetime.datetime.now().isoformat(timespec="seconds"), label,
                         f"{used_gb:.2f}", f"{free_gb:.1f}"])
    logger.info("Storage after %s: run folder %.2f GB, %.1f GB free on disk", label, used_gb, free_gb)
    return used_gb, free_gb
