"""Record the software versions of a run in ``<work_dir>/logs/versions.json``.

So every result can say which SNAP, sarpyx, phidown, pystamps, StaMPS and
pipeline version made it. The pipeline version is the git commit of this
repository; the Docker image has no .git folder, so there it comes from the
environment variable ``SNAP_STAMPS_COMMIT``, which the image build sets.
"""

import importlib.metadata
import json
import os
import platform
import subprocess
from pathlib import Path

VERSIONS_FILE = "versions.json"
PACKAGES = ("sarpyx", "phidown", "pystamps-insar", "snaphu", "numpy", "scipy", "gdal")
REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
STAMPS_DIR = REPOSITORY_ROOT / "third_party" / "StaMPS"
PIPELINE_COMMIT_ENV = "SNAP_STAMPS_COMMIT"  # set in the Docker image (build argument GIT_COMMIT)


def _git_commit(folder):
    """Return the git commit of ``folder`` (with '-dirty' for uncommitted changes), or None."""
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=folder, capture_output=True, text=True,
                                check=True).stdout.strip()
        changes = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=folder,
                                 capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return f"{commit}-dirty" if changes else commit


def pipeline_commit():
    """Return the commit of this pipeline: from git, else from ``SNAP_STAMPS_COMMIT``, else None."""
    return _git_commit(REPOSITORY_ROOT) or os.environ.get(PIPELINE_COMMIT_ENV) or None


def snap_version(gpt):
    """Return the SNAP version from the installation's VERSION.txt next to gpt's bin folder, or None."""
    version_file = Path(gpt).resolve().parent.parent / "VERSION.txt"
    if not version_file.exists():
        return None
    for line in version_file.read_text().splitlines():
        if "version" in line.lower():
            return line.strip()
    return version_file.read_text().strip().splitlines()[0]


def collect_versions(gpt):
    """Return a dict with the versions of SNAP, the Python packages, StaMPS and this pipeline."""
    versions = {
        "python": platform.python_version(),
        "snap_stamps_pipeline": pipeline_commit(),
        "snap": snap_version(gpt),
        # The StaMPS checkout is modified on purpose (csh shebang), so '-dirty' is expected there.
        "stamps_tools": _git_commit(STAMPS_DIR) if STAMPS_DIR.exists() else None,
    }
    for package in PACKAGES:
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def write_versions(log_dir, gpt):
    """Write ``versions.json`` into ``log_dir`` and return its path."""
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / VERSIONS_FILE
    path.write_text(json.dumps(collect_versions(gpt), indent=2) + "\n")
    return path
