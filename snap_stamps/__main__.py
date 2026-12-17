"""Command line entry point: ``python -m snap_stamps run <config.yaml>``.

Steps run in this order and can be selected with ``--steps``:
    download  optional: fetch missing bursts from CDSE with phidown (download.enabled)
    snap      SNAP via sarpyx: per date assemble bursts, coregister (ESD), interferogram,
              subset to the AOI, StaMPS export
    prep      StaMPS mt_prep_snap: PS candidates (amplitude dispersion), parms.mat
    stamps    pystamps: StaMPS steps 1-8 (no MATLAB)
    export    PS points with velocity and displacement time series -> GeoParquet/CSV
    compare   comparison with EGMS (only if comparison.egms_file is set)

``--resume`` continues an interrupted 'stamps' step: pystamps keeps the results of
finished steps and patches instead of recomputing them from pystamps.start_step.
"""

import argparse
import importlib
import logging
import shutil
import sys

from .config import ConfigError, load_config
from .storage import check_run_size, log_storage
from .versions import write_versions

# step name -> (module, function); imported only when the step runs, so e.g.
# the export does not need SNAP/sarpyx to be importable.
STEPS = {
    "download": ("burst_download", "run_download"),
    "snap": ("snap_processing", "run_snap"),
    "prep": ("stamps_prep", "run_stamps_prep"),
    "stamps": ("pystamps_step", "run_pystamps"),
    "export": ("ps_export", "run_export"),
    "compare": ("egms_comparison", "run_comparison"),
}


def parse_arguments(argv):
    """Parse the command line arguments."""
    parser = argparse.ArgumentParser(
        prog="python -m snap_stamps",
        description="SNAP (sarpyx) -> StaMPS (pystamps) persistent scatterer pipeline.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run", help="Run pipeline steps.")
    run_parser.add_argument("config", help="Pipeline configuration YAML file.")
    run_parser.add_argument(
        "--steps", nargs="+", choices=list(STEPS), default=list(STEPS),
        help="Steps to run (default: all, in pipeline order).",
    )
    run_parser.add_argument(
        "--resume", action="store_true",
        help="stamps step: keep the pystamps results of an interrupted run and compute only "
             "the missing steps and patches (default: recompute from pystamps.start_step).",
    )
    return parser.parse_args(argv)


def setup_logging(log_file):
    """Log to the console and to ``log_file``."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(log_file)],
        force=True,
    )


def run_step(name, config, resume=False):
    """Import and run one pipeline step; ``resume`` (``--resume``) is used by the 'stamps' step only."""
    module_name, function_name = STEPS[name]
    module = importlib.import_module(f"{__package__}.{module_name}")
    step_function = getattr(module, function_name)
    if name == "stamps":
        step_function(config, resume=resume)
    else:
        step_function(config)


def main(argv=None):
    """Run the selected pipeline steps; return a process exit code."""
    arguments = parse_arguments(argv)
    try:
        config = load_config(arguments.config)
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 2

    config.paths.work_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(config.log_dir / "pipeline.log")
    # Keep a copy of the config next to the results for reproducibility.
    shutil.copyfile(arguments.config, config.paths.work_dir / "pipeline_config.yaml")
    write_versions(config.log_dir, config.snap.gpt)

    logger = logging.getLogger(__name__)
    selected = [name for name in STEPS if name in arguments.steps]
    for name in selected:
        logger.info("=== Step: %s ===", name)
        # A run folder that already holds more than storage.max_run_gb stops the run here.
        check_run_size(config.paths.work_dir, config.storage.max_run_gb, f"step '{name}'")
        run_step(name, config, resume=arguments.resume)
        log_storage(config.paths.work_dir, config.log_dir, name)
    logger.info("Finished steps: %s", ", ".join(selected))
    return 0


if __name__ == "__main__":
    sys.exit(main())
