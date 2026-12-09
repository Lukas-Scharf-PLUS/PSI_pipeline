"""StaMPS step: run StaMPS steps 1-8 with pystamps (no MATLAB).

pystamps (ESA Phi-lab, package ``pystamps-insar``) re-implements the StaMPS
MATLAB steps in Python with compiled Rust kernels:

    1 load candidates      2 phase noise (gamma)    3 select PS     4 weed PS
    5 merge patches        6 unwrap (3-D, SNAPHU)   7 DEM/look-angle error (SCLA)
    8 spatially correlated noise

It works on the StaMPS folder in place (``PATCH_*`` from the prep step, results
as MATLAB ``.mat`` files at the folder root) and skips steps whose output files
already exist. The step range and the kernel type (``native`` Rust or
``python`` reference code) come from the config section ``pystamps``.
"""

import importlib.util
import logging
import os
import shutil
import sys
from pathlib import Path

import yaml

from .shell import run_command

logger = logging.getLogger(__name__)

# Kernels that pystamps-insar 0.1.2 can run in Rust ('native') or in Python.
PYSTAMPS_KERNELS = (
    "stage2_grid_accumulate",
    "stage2_histogram",
    "stage2_topofit",
    "stage2_topofit_row_invariant",
    "stage2_topofit_coh_row_invariant",
    "stage4_edge_stats",
    "stage7_scla",
    "stage8_edge_noise",
)


def snaphu_executable():
    """Return the SNAPHU program bundled with the conda package 'snaphu' (used in step 6).

    Raises
    ------
    FileNotFoundError
        If the package or its bundled program is missing.
    """
    spec = importlib.util.find_spec("snaphu")
    if spec is None or not spec.submodule_search_locations:
        raise FileNotFoundError("Python package 'snaphu' not installed (see environment.yml)")
    program = Path(spec.submodule_search_locations[0]) / "snaphu"
    if not program.exists():
        raise FileNotFoundError(f"SNAPHU program not found in the snaphu package: {program}")
    return program


def write_pystamps_config(path, kernels, cpu_workers):
    """Write the pystamps run config (kernel type, CPU workers, external programs) and return its path."""
    triangle = shutil.which("triangle", path=str(Path(sys.executable).parent)) or "triangle"
    settings = {
        "runtime": {
            "backend": "auto",
            "stage2_kernel_backend": kernels,
            "kernel_backend_overrides": {name: kernels for name in PYSTAMPS_KERNELS},
            "cpu_workers": cpu_workers,
            "stage2_native_threads": cpu_workers,
        },
        "tools": {"snaphu": str(snaphu_executable()), "triangle": triangle},
    }
    path = Path(path)
    path.write_text(yaml.safe_dump(settings, sort_keys=False))
    return path


def run_pystamps(config):
    """Pipeline step 'stamps': run the configured pystamps steps on the StaMPS folder.

    Raises
    ------
    FileNotFoundError
        If the prep step has not run (no PATCH_* folder or parms.mat).
    shell.CommandFailedError
        If pystamps fails.
    """
    stamps_dir = config.stamps_dir
    if not list(stamps_dir.glob("PATCH_*")) or not (stamps_dir / "parms.mat").exists():
        raise FileNotFoundError(f"No PATCH_* folders or parms.mat in {stamps_dir}: run the 'prep' step first")
    pystamps_config = write_pystamps_config(config.log_dir / "pystamps_config.yaml", config.pystamps.kernels,
                                            config.pystamps.cpu_workers)
    program = Path(sys.executable).parent / "pystamps"
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    run_command(
        [program, "--config", pystamps_config, "run", "--dataset", stamps_dir,
         "--start-step", config.pystamps.start_step, "--end-step", config.pystamps.end_step,
         "--cpu-workers", config.pystamps.cpu_workers],
        log_file=config.log_dir / "pystamps.log",
        cwd=stamps_dir,
        env=env,
        echo=True,
    )
