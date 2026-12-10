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

Memory: pystamps runs the patch steps of all patches at the same time in separate
processes. Step 4 (weeding) needs several GB per patch, so most steps run one
patch at a time; only step 3 (PS selection: one CPU core, little memory per patch)
runs ``pystamps.parallel_patches`` patches at once. pystamps is started once per
group of steps, each time with a memory limit per process (the configured limit,
divided by the number of patches running at once), so a step that needs too much
stops with an error instead of exhausting the machine.
"""

import importlib.util
import logging
import os
import shutil
import sys
from pathlib import Path

import yaml

from .bursts import build_stack
from .shell import CommandFailedError, run_command
from .stamps_parameters import build_parameters, geometry_from_rslc_par, write_parms_mat

logger = logging.getLogger(__name__)

PYSTAMPS_HOME_FOLDER = "pystamps_home"  # HOME of the pystamps process, inside the run folder
# Steps whose patches may run at the same time (step 3 uses one CPU core and little memory
# per patch). All other steps run one patch at a time; step 4 needs several GB per patch.
PARALLEL_PATCH_STEPS = (3,)
DEFAULT_MEMORY_FRACTION = 0.75  # memory limit of pystamps if pystamps.memory_limit_gb is not set
BYTES_PER_GB = 1024 ** 3
# Messages in pystamps' log when an allocation failed (Rust kernels, numpy, OpenBLAS).
OUT_OF_MEMORY_MARKERS = ("memory allocation of", "MemoryError", "Unable to allocate",
                         "OpenBLAS error: Memory allocation")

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


def kernel_threads(cpu_workers):
    """Return the number of threads for pystamps' kernels: ``cpu_workers``, or all CPUs if it is 0."""
    return cpu_workers if cpu_workers > 0 else max(1, os.cpu_count() or 1)


def write_pystamps_config(path, kernels, cpu_workers, patches_at_once):
    """Write the pystamps run config (kernel type, threads, external programs) and return its path.

    pystamps' own ``cpu_workers`` is the number of patches it processes at the same
    time (in separate processes) in its patch steps; here it is ``patches_at_once``.
    The kernels inside a patch use ``kernel_threads(cpu_workers)`` threads.
    """
    triangle = shutil.which("triangle", path=str(Path(sys.executable).parent)) or "triangle"
    settings = {
        "runtime": {
            "backend": "auto",   # not 'threads': pystamps would then use its Python kernels in steps 3-4
            "stage2_kernel_backend": kernels,
            "kernel_backend_overrides": {name: kernels for name in PYSTAMPS_KERNELS},
            "cpu_workers": patches_at_once,
            # Set explicitly: pystamps would otherwise run step 2 with 'cpu_workers' threads.
            "stage2_native_threads": kernel_threads(cpu_workers),
        },
        "tools": {"snaphu": str(snaphu_executable()), "triangle": triangle},
    }
    path = Path(path)
    path.write_text(yaml.safe_dump(settings, sort_keys=False))
    return path


def step_groups(start_step, end_step, parallel_patches):
    """Split the steps ``start_step``..``end_step`` into groups that run with the same patches at once.

    Returns a list of ``(first_step, last_step, patches_at_once)``, e.g. for steps
    1-8 and 4 parallel patches: ``[(1, 2, 1), (3, 3, 4), (4, 8, 1)]``.
    """
    groups = []
    for step in range(start_step, end_step + 1):
        patches_at_once = parallel_patches if step in PARALLEL_PATCH_STEPS else 1
        if groups and groups[-1][2] == patches_at_once:
            groups[-1] = (groups[-1][0], step, patches_at_once)
        else:
            groups.append((step, step, patches_at_once))
    return groups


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


def total_memory_bytes():
    """Return the physical memory (RAM) of this machine in bytes."""
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")


def memory_limit_bytes(pystamps_config):
    """Return the memory limit for the pystamps process: the configured GB, or 75 % of the RAM."""
    if pystamps_config.memory_limit_gb is not None:
        return int(pystamps_config.memory_limit_gb * BYTES_PER_GB)
    return int(DEFAULT_MEMORY_FRACTION * total_memory_bytes())


def ran_out_of_memory(log_file, tail_bytes=20000):
    """Return True if the end of the pystamps log shows a failed memory allocation."""
    log_file = Path(log_file)
    if not log_file.exists():
        return False
    with open(log_file, "rb") as log:
        log.seek(max(0, log_file.stat().st_size - tail_bytes))
        tail = log.read().decode("utf-8", errors="replace")
    return any(marker in tail for marker in OUT_OF_MEMORY_MARKERS)


def pystamps_environment(config):
    """Return the environment for the pystamps process (PATH, HOME for its cache, thread count)."""
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    # pystamps 0.1.2 keeps a cache (random-phase histograms of step 2) at
    # Path.home()/.cache/pystamps, which cannot be configured. Pointing HOME
    # into the run folder keeps that cache with the run and works where the real home
    # folder is read-only (e.g. sandboxes).
    pystamps_home = config.paths.work_dir / PYSTAMPS_HOME_FOLDER
    pystamps_home.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(pystamps_home)
    if config.pystamps.cpu_workers > 0:
        # Some Rust kernels (e.g. the weeding of step 4) take their thread count from
        # os.cpu_count() and need memory per thread; PYTHON_CPU_COUNT (Python >= 3.13)
        # sets what os.cpu_count() returns inside pystamps.
        env["PYTHON_CPU_COUNT"] = str(config.pystamps.cpu_workers)
    return env


def run_step_group(config, first_step, last_step, patches_at_once, env):
    """Run pystamps for the steps ``first_step``..``last_step`` with ``patches_at_once`` patches at a time.

    Raises
    ------
    shell.CommandFailedError
        If pystamps fails (with a hint if it hit its memory limit).
    """
    steps = f"{first_step}-{last_step}"
    pystamps_config = write_pystamps_config(config.log_dir / f"pystamps_config_steps{steps}.yaml",
                                            config.pystamps.kernels, config.pystamps.cpu_workers,
                                            patches_at_once)
    limit = memory_limit_bytes(config.pystamps) // patches_at_once
    logger.info("pystamps steps %s: %d patch(es) at a time, %d kernel threads, memory limit %.1f GB per process",
                steps, patches_at_once, kernel_threads(config.pystamps.cpu_workers), limit / BYTES_PER_GB)
    log_file = config.log_dir / "pystamps.log"
    try:
        run_command(
            [Path(sys.executable).parent / "pystamps", "--config", pystamps_config, "run",
             "--dataset", config.stamps_dir, "--start-step", first_step, "--end-step", last_step,
             "--cpu-workers", patches_at_once],
            log_file=log_file,
            cwd=config.stamps_dir,
            env=env,
            echo=True,
            memory_limit_bytes=limit,
        )
    except CommandFailedError as error:
        if not ran_out_of_memory(log_file):
            raise
        raise CommandFailedError(
            f"{error}\npystamps steps {steps} reached the memory limit of {limit / BYTES_PER_GB:.1f} GB "
            "per process. Use more StaMPS patches (stamps.range_patches / stamps.azimuth_patches, then "
            "rerun 'prep'), fewer pystamps.parallel_patches or pystamps.cpu_workers, or a higher "
            "pystamps.memory_limit_gb."
        ) from error


def run_pystamps(config):
    """Pipeline step 'stamps': write parms.mat and run the configured pystamps steps on the StaMPS folder.

    Raises
    ------
    FileNotFoundError
        If the prep step has not run (no PATCH_* folder).
    shell.CommandFailedError
        If pystamps fails (with a hint if it hit its memory limit).
    """
    stamps_dir = config.stamps_dir
    patch_count = len(list(stamps_dir.glob("PATCH_*")))
    if patch_count == 0:
        raise FileNotFoundError(f"No PATCH_* folders in {stamps_dir}: run the 'prep' step first")
    write_stamps_parameters(config)
    removed = remove_step_markers(stamps_dir, config.pystamps.start_step)
    if removed:
        logger.info("Steps %d-%d will be recomputed (%d result files of an earlier run removed)",
                    config.pystamps.start_step, config.pystamps.end_step, len(removed))
    env = pystamps_environment(config)
    parallel_patches = min(config.pystamps.parallel_patches, patch_count)  # no more than there are
    for first_step, last_step, patches_at_once in step_groups(
            config.pystamps.start_step, config.pystamps.end_step, parallel_patches):
        run_step_group(config, first_step, last_step, patches_at_once, env)
