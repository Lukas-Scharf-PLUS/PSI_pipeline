"""StaMPS step: run StaMPS steps 1-8 with pystamps (no MATLAB).

pystamps (ESA Phi-lab, package ``pystamps-insar``) re-implements the StaMPS
MATLAB steps in Python with compiled Rust kernels:

    1 load candidates      2 phase noise (gamma)    3 select PS     4 weed PS
    5 merge patches        6 unwrap (3-D, SNAPHU)   7 DEM/look-angle error (SCLA)
    8 mean velocity and unwrapping noise (StaMPS' step 8 would filter
      spatially correlated noise; see README, known issues)

It works on the StaMPS folder in place (``PATCH_*`` from the prep step, results
as MATLAB ``.mat`` files at the folder root). The step range and the kernel type
(``native`` Rust or ``python`` reference code) come from the config section
``pystamps``.

This step first writes ``parms.mat`` from the config, so a changed StaMPS
parameter takes effect without redoing the candidate selection. pystamps itself
skips every step whose output file already exists; like StaMPS'
``stamps(start, end)``, steps from ``pystamps.start_step`` on are recomputed
here by deleting their "step done" files first.
"""

import importlib.util
import logging
import os
import shutil
import sys
from pathlib import Path

import yaml

from .bursts import build_stack
from .shell import run_command
from .stamps_parameters import build_parameters, geometry_from_rslc_par, write_parms_mat

logger = logging.getLogger(__name__)

PYSTAMPS_HOME_FOLDER = "pystamps_home"  # HOME of the pystamps process, inside the run folder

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


def write_stamps_parameters(config):
    """Write ``parms.mat`` (StaMPS defaults + config overrides) into the StaMPS folder; return its path.

    Wavelength and heading are read from the reference SLC's ``.rslc.par``.
    """
    reference_date = build_stack(config).reference_date
    reference_par = config.stamps_dir / "rslc" / f"{reference_date}.rslc.par"
    wavelength, heading = geometry_from_rslc_par(reference_par)
    parameters = build_parameters(config.stamps.parameters, wavelength, heading)
    parms_file = write_parms_mat(config.stamps_dir, parameters)
    logger.info("Wrote %s (lambda %.5f m, heading %.2f deg, %d overrides from the config)",
                parms_file, wavelength, heading, len(config.stamps.parameters))
    return parms_file


def remove_step_markers(stamps_dir, start_step):
    """Delete pystamps' "step done" files of all steps from ``start_step`` on; return the deleted paths.

    pystamps decides from one file per step (e.g. ``phuw2.mat`` for step 6) whether
    a step is done, and skips it if the file exists. Deleting these files makes
    pystamps recompute the steps, with the current ``parms.mat``.
    """
    from pystamps.io.dataset import MERGED_STAGE_ARTIFACTS, PATCH_STAGE_ARTIFACTS

    stamps_dir = Path(stamps_dir)
    markers = [path for step, name in PATCH_STAGE_ARTIFACTS.items() if step >= start_step
               for path in stamps_dir.glob(f"PATCH_*/{name}")]
    markers += [stamps_dir / name for step, name in MERGED_STAGE_ARTIFACTS.items()
                if step >= start_step and (stamps_dir / name).exists()]
    for path in markers:
        path.unlink()
    return markers


def run_pystamps(config):
    """Pipeline step 'stamps': write parms.mat and run the configured pystamps steps on the StaMPS folder.

    Raises
    ------
    FileNotFoundError
        If the prep step has not run (no PATCH_* folder).
    shell.CommandFailedError
        If pystamps fails.
    """
    stamps_dir = config.stamps_dir
    if not list(stamps_dir.glob("PATCH_*")):
        raise FileNotFoundError(f"No PATCH_* folders in {stamps_dir}: run the 'prep' step first")
    write_stamps_parameters(config)
    removed = remove_step_markers(stamps_dir, config.pystamps.start_step)
    if removed:
        logger.info("Steps %d-%d will be recomputed (%d result files of an earlier run removed)",
                    config.pystamps.start_step, config.pystamps.end_step, len(removed))
    pystamps_config = write_pystamps_config(config.log_dir / "pystamps_config.yaml", config.pystamps.kernels,
                                            config.pystamps.cpu_workers)
    program = Path(sys.executable).parent / "pystamps"
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    # pystamps 0.1.2 keeps a cache (random-phase histograms of step 2) at
    # Path.home()/.cache/pystamps, which cannot be configured. Pointing HOME
    # into the run folder keeps that cache with the run and works where the real home
    # folder is read-only (e.g. sandboxes).
    pystamps_home = config.paths.work_dir / PYSTAMPS_HOME_FOLDER
    pystamps_home.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(pystamps_home)
    run_command(
        [program, "--config", pystamps_config, "run", "--dataset", stamps_dir,
         "--start-step", config.pystamps.start_step, "--end-step", config.pystamps.end_step,
         "--cpu-workers", config.pystamps.cpu_workers],
        log_file=config.log_dir / "pystamps.log",
        cwd=stamps_dir,
        env=env,
        echo=True,
    )
