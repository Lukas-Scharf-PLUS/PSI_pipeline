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
skips every step (and every patch of a patch step) whose output file already
exists; like StaMPS' ``stamps(start, end)``, steps from ``pystamps.start_step`` on
are recomputed here by deleting their "step done" files first. With ``--resume``
these files are kept, so a run that stopped (e.g. at the memory limit) continues
with the missing steps and patches.

Memory: pystamps runs the patch steps of all patches at the same time in separate
processes. Step 4 (weeding) needs several GB per patch, so most steps run one
patch at a time; only step 3 (PS selection: one CPU core, little memory per patch)
runs ``pystamps.parallel_patches`` patches at once. pystamps is started once per
group of steps, each time with a memory limit per process (the configured limit,
divided by the number of patches running at once), so a step that needs too much
stops with an error instead of exhausting the machine.

Steps 5-8 work on all PS together (step 5 merges the patches). With
``pystamps.merge_parts`` > 1 they run once per part of the StaMPS folder instead
(stamps_parts.py): the patch steps 1-4 run on the whole folder, then steps 5-8
on every part folder in turn. The export joins the parts.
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
from .stamps_parts import check_unwrap_grid, plan_parts, prepare_part_folders

logger = logging.getLogger(__name__)

PYSTAMPS_HOME_FOLDER = "pystamps_home"  # HOME of the pystamps process, inside the run folder
# Steps whose patches may run at the same time (step 3 uses one CPU core and little memory
# per patch). All other steps run one patch at a time; step 4 needs several GB per patch.
PARALLEL_PATCH_STEPS = (3,)
# Step 5 merges the patches; with pystamps.merge_parts > 1 it and the steps after it run per part.
MERGE_STEP = 5
UNWRAP_STEP = 6
DEFAULT_MEMORY_FRACTION = 0.75  # memory limit of pystamps if pystamps.memory_limit_gb is not set
BYTES_PER_GB = 1024 ** 3
# Memory limit of the container (cgroup v2, then cgroup v1). In a container, e.g. a
# Kubernetes pod, the limit is usually far below the RAM of the machine, which
# SC_PHYS_PAGES reports. A process above the limit is killed (OOMKilled) without a
# message, so the default limit of pystamps must be a share of the container's limit.
CGROUP_MEMORY_LIMIT_FILES = (Path("/sys/fs/cgroup/memory.max"),
                             Path("/sys/fs/cgroup/memory/memory.limit_in_bytes"))
CGROUP_NO_LIMIT = "max"  # cgroup v2 value for "no limit"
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
    """Write ``parms.mat`` (StaMPS defaults + config overrides) into the StaMPS folder.

    Wavelength and heading are read from the reference SLC's ``.rslc.par``.
    Returns the parameters (dict, StaMPS names) that were written.
    """
    reference_date = build_stack(config).reference_date
    reference_par = config.stamps_dir / "rslc" / f"{reference_date}.rslc.par"
    wavelength, heading = geometry_from_rslc_par(reference_par)
    parameters = build_parameters(config.stamps.parameters, wavelength, heading)
    parms_file = write_parms_mat(config.stamps_dir, parameters)
    logger.info("Wrote %s (lambda %.5f m, heading %.2f deg, %d overrides from the config)",
                parms_file, wavelength, heading, len(config.stamps.parameters))
    return parameters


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


def patches_to_compute(stamps_dir, step):
    """Return the PATCH_* folders that do not have the result file of ``step`` yet.

    pystamps skips a patch whose result file of the step exists (e.g. ``select1.mat``
    for step 3), so only these patches are computed. For a step that has no result
    file per patch (steps 6-8 work on the merged dataset) all patches are returned.
    """
    from pystamps.io.dataset import PATCH_STAGE_ARTIFACTS

    patches = sorted(Path(stamps_dir).glob("PATCH_*"))
    result_name = PATCH_STAGE_ARTIFACTS.get(step)
    if result_name is None:
        return patches
    return [patch for patch in patches if not (patch / result_name).exists()]


def container_memory_limit_bytes(limit_files=CGROUP_MEMORY_LIMIT_FILES):
    """Return the memory limit of the container (cgroup) this process runs in, in bytes.

    Parameters
    ----------
    limit_files : sequence of Path
        cgroup files to read, the first that exists is used (default: cgroup v2, then v1).

    Returns
    -------
    int | None
        The limit, or None if there is none ("max" in cgroup v2, no readable file, e.g.
        outside a container). cgroup v1 reports "no limit" as a huge number, which
        ``usable_memory_bytes`` then ignores because it is larger than the RAM.
    """
    for limit_file in limit_files:
        try:
            text = Path(limit_file).read_text().strip()
        except OSError:
            continue
        if text == CGROUP_NO_LIMIT:
            return None
        try:
            return int(text)
        except ValueError:
            logger.warning("Unexpected content in %s: %r; ignoring the container memory limit", limit_file, text)
            return None
    return None


def usable_memory_bytes():
    """Return the memory this process may use: the RAM, or the container's limit if that is lower."""
    ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    container_limit = container_memory_limit_bytes()
    return ram if container_limit is None else min(ram, container_limit)


def memory_limit_bytes(pystamps_config):
    """Return the memory limit for the pystamps process.

    The configured ``pystamps.memory_limit_gb`` (GiB), or 75 % of the usable memory: the
    RAM, or the container's memory limit if that is lower (see ``usable_memory_bytes``).
    """
    if pystamps_config.memory_limit_gb is not None:
        return int(pystamps_config.memory_limit_gb * BYTES_PER_GB)
    return int(DEFAULT_MEMORY_FRACTION * usable_memory_bytes())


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


def run_step_group(config, first_step, last_step, patches_at_once, env, dataset_dir=None):
    """Run pystamps for the steps ``first_step``..``last_step`` with ``patches_at_once`` patches at a time.

    ``dataset_dir`` is the StaMPS folder to work on: the run's StaMPS folder
    (default) or the folder of one part (stamps_parts.py).

    Raises
    ------
    shell.CommandFailedError
        If pystamps fails (with a hint if it hit its memory limit).
    """
    steps = f"{first_step}-{last_step}"
    dataset_dir = config.stamps_dir if dataset_dir is None else dataset_dir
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
             "--dataset", dataset_dir, "--start-step", first_step, "--end-step", last_step,
             "--cpu-workers", patches_at_once],
            log_file=log_file,
            cwd=dataset_dir,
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
            "rerun 'prep'), fewer pystamps.parallel_patches or pystamps.cpu_workers, a higher "
            "pystamps.memory_limit_gb, or for steps 5-8 more pystamps.merge_parts. Run the 'stamps' "
            "step again with --resume to keep the finished steps and patches."
        ) from error


def run_pystamps(config, resume=False):
    """Pipeline step 'stamps': write parms.mat and run the configured pystamps steps on the StaMPS folder.

    Parameters
    ----------
    config : PipelineConfig
        The pipeline configuration (sections ``stamps`` and ``pystamps``).
    resume : bool
        Continue an interrupted run (command line ``--resume``): keep the result files
        of finished steps and patches, so pystamps computes only what is missing. The
        StaMPS parameters must not have changed since then, or the patches would be
        computed with different parameters. Default: the steps from
        ``pystamps.start_step`` on are recomputed.

    Raises
    ------
    FileNotFoundError
        If the prep step has not run (no PATCH_* folder).
    stamps_parts.StampsPartsError
        With ``pystamps.merge_parts`` > 1: if a part is too narrow for step 6 (checked
        before any step runs) or the parts changed although their results are kept.
    shell.CommandFailedError
        If pystamps fails (with a hint if it hit its memory limit).
    """
    stamps_dir = config.stamps_dir
    patch_count = len(list(stamps_dir.glob("PATCH_*")))
    if patch_count == 0:
        raise FileNotFoundError(f"No PATCH_* folders in {stamps_dir}: run the 'prep' step first")
    parameters = write_stamps_parameters(config)
    start_step, end_step = config.pystamps.start_step, config.pystamps.end_step
    in_parts = config.pystamps.merge_parts > 1
    plan = plan_parts(stamps_dir, config.pystamps.merge_parts) if in_parts and end_step >= MERGE_STEP else None
    if plan is not None and start_step <= UNWRAP_STEP <= end_step:
        # Before the patch steps (hours) and before any part: a part that is too narrow
        # would otherwise stop the run after the parts before it were processed.
        check_unwrap_grid(stamps_dir, plan, parameters)
    if resume:
        logger.info("Resuming: the results of finished pystamps steps and patches are kept")
    else:
        removed = remove_step_markers(stamps_dir, config.pystamps.start_step)
        if removed:
            logger.info("Steps %d-%d will be recomputed (%d result files of an earlier run removed)",
                        config.pystamps.start_step, config.pystamps.end_step, len(removed))
    env = pystamps_environment(config)
    # In parts, the whole StaMPS folder only gets the patch steps before the merge.
    last_step_on_all_patches = min(end_step, MERGE_STEP - 1) if in_parts else end_step
    if start_step <= last_step_on_all_patches:
        run_steps_on_folder(config, start_step, last_step_on_all_patches, min(config.pystamps.parallel_patches,
                                                                              patch_count), env)
    if plan is not None:
        run_merged_steps_in_parts(config, plan, max(start_step, MERGE_STEP), end_step, resume, env)


def run_steps_on_folder(config, start_step, end_step, parallel_patches, env):
    """Run pystamps steps ``start_step``..``end_step`` on the run's StaMPS folder, in groups (see step_groups)."""
    for first_step, last_step, patches_at_once in step_groups(start_step, end_step, parallel_patches):
        if patches_at_once > 1:
            # The memory limit is split between the patches that run at once. After a
            # resume fewer patches may be left, and each of them gets a larger share.
            patches_left = len(patches_to_compute(config.stamps_dir, first_step))
            patches_at_once = max(1, min(patches_at_once, patches_left))
        run_step_group(config, first_step, last_step, patches_at_once, env)


def run_merged_steps_in_parts(config, plan, first_step, last_step, resume, env):
    """Run pystamps steps ``first_step``..``last_step`` (5 or later) once per part (stamps_parts.py).

    ``plan`` is the plan of the parts (``stamps_parts.plan_parts``); their folders are made (or kept, after
    ``--resume`` or when only steps after 5 are rerun) and pystamps runs on each
    part folder in turn, one patch at a time.

    Raises
    ------
    stamps_parts.StampsPartsError
        If the parts changed although their results are to be kept.
    shell.CommandFailedError
        If pystamps fails in one of the parts.
    """
    part_dirs = prepare_part_folders(config.stamps_dir, plan, keep_results=resume or first_step > MERGE_STEP)
    for number, (part, part_dir) in enumerate(zip(plan, part_dirs), start=1):
        if not resume:
            # Through the links this also removes the per-patch results of step 5, which
            # are recomputed anyway when step 5 is rerun.
            remove_step_markers(part_dir, first_step)
        logger.info("Part %d of %d (%s): range %d-%d, %d patches, %d PS candidates",
                    number, len(plan), part["name"], *part["range"], len(part["patches"]), part["candidates"])
        run_step_group(config, first_step, last_step, 1, env, dataset_dir=part_dir)
