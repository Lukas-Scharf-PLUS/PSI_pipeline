"""Prep step: select PS candidates with StaMPS' mt_prep_snap and write parms.mat.

``mt_prep_snap`` is the original StaMPS interface to SNAP (csh script plus small
C++ programs, built by ``scripts/install_stamps_tools.sh``; no MATLAB). From the
SNAP export (rslc/, diff0/, geo/, dem/) it

1. calibrates the amplitudes of all SLCs (``calamp``),
2. selects candidate pixels whose amplitude dispersion (std/mean of the
   amplitude over time) is below ``stamps.da_threshold`` (``selpsc_patch``),
3. extracts lon/lat, DEM height and the interferometric phase of each candidate
   (``psclonlat``, ``pscdem``, ``pscphase``) into ``PATCH_*/pscands.1.*``.

It is started through sarpyx (``sarpyx.snapflow.stamps.run_stamps_prep``), the
same way sarpyx's SNAP2StaMPS recipe does it. Its one MATLAB call (default
parameters) fails harmlessly ("matlab: Command not found"): the parameters are
written in Python afterwards (``stamps_parameters.py``).
"""

import logging
import os
import sys
from pathlib import Path

from .bursts import build_stack
from .stamps_parameters import build_parameters, geometry_from_rslc_par, read_par_value, write_parms_mat

logger = logging.getLogger(__name__)

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
STAMPS_BIN = REPOSITORY_ROOT / "third_party" / "StaMPS" / "bin"
PREP_COMMAND = STAMPS_BIN / "mt_prep_snap"


class StampsExportError(RuntimeError):
    """Raised when the SNAP export in the StaMPS folder is incomplete or inconsistent."""


def check_export(stamps_dir, reference_date, secondary_dates):
    """Check that the SNAP export is complete and all images have the same size.

    mt_prep_snap reads every ``rslc/*.rslc`` and ``diff0/*.diff`` with the size of
    the reference, so a missing or differently cut date would silently give
    wrong candidates.

    Returns
    -------
    tuple[int, int]
        Width (range samples) and length (azimuth lines) of the images.

    Raises
    ------
    StampsExportError
        If a date is missing, an extra date is present, or the image sizes differ.
    """
    stamps_dir = Path(stamps_dir)
    expected = {reference_date, *secondary_dates}
    rslc_dates = {path.name.split(".")[0] for path in (stamps_dir / "rslc").glob("*.rslc")}
    diff_dates = {path.stem.split("_")[-1] for path in (stamps_dir / "diff0").glob("*.diff")}
    problems = []
    if rslc_dates != expected:
        problems.append(f"rslc dates missing: {sorted(expected - rslc_dates)}, extra: {sorted(rslc_dates - expected)}")
    if diff_dates != set(secondary_dates):
        problems.append(f"diff0 dates missing: {sorted(set(secondary_dates) - diff_dates)}, "
                        f"extra: {sorted(diff_dates - set(secondary_dates))}")
    if not list((stamps_dir / "geo").glob("*.lat")) or not list((stamps_dir / "geo").glob("*dem.rdc")):
        problems.append("geo/ lacks the reference .lat/.lon or *dem.rdc file")
    if problems:
        raise StampsExportError("SNAP export is incomplete (run the 'snap' step again): " + "; ".join(problems))

    sizes = {}
    for par_file in sorted((stamps_dir / "rslc").glob("*.rslc.par")):
        sizes[par_file.name] = (int(read_par_value(par_file, "range_samples")),
                                int(read_par_value(par_file, "azimuth_lines")))
    if len(set(sizes.values())) != 1:
        raise StampsExportError(f"Exported images have different sizes (width, length): {sizes}")
    return next(iter(sizes.values()))


def remove_old_stamps_results(stamps_dir):
    """Delete pystamps/StaMPS results of an earlier run (``*.mat`` in the StaMPS folder).

    New candidates make them invalid, and pystamps would otherwise skip steps
    whose output files already exist ('skipped_existing') and keep old results.
    mt_prep_snap removes the old PATCH_* folders itself.
    """
    removed = 0
    for path in Path(stamps_dir).glob("*.mat"):
        path.unlink()
        removed += 1
    if removed:
        logger.info("Removed %d result files of an earlier StaMPS run", removed)


def stamps_environment():
    """Return the environment for the StaMPS scripts: StaMPS bin and this Python's bin first on PATH.

    The scripts need tcsh and gawk, which come from the conda environment of the
    running Python, even if the environment was not activated in the shell.
    """
    env = os.environ.copy()
    env_bin = Path(sys.executable).parent
    env["PATH"] = os.pathsep.join([str(STAMPS_BIN), str(env_bin), env.get("PATH", "")])
    return env


def run_stamps_prep(config):
    """Pipeline step 'prep': PS candidates with mt_prep_snap, then parms.mat.

    Raises
    ------
    FileNotFoundError
        If the StaMPS tools are not built (scripts/install_stamps_tools.sh).
    StampsExportError
        If the SNAP export is incomplete.
    """
    from sarpyx.snapflow.stamps import run_stamps_prep as sarpyx_stamps_prep

    if not PREP_COMMAND.exists():
        raise FileNotFoundError(f"{PREP_COMMAND} not found: run 'bash scripts/install_stamps_tools.sh' first")
    stack = build_stack(config)
    width, length = check_export(config.stamps_dir, stack.reference_date, stack.secondary_dates)
    logger.info("SNAP export complete: %d SLCs, %d interferograms, %d x %d pixels (width x length)",
                len(stack.dates), len(stack.secondary_dates), width, length)
    remove_old_stamps_results(config.stamps_dir)

    prep = config.stamps
    result = sarpyx_stamps_prep(
        target_folder=config.stamps_dir,
        master_date=stack.reference_date,
        method="snap",
        da_threshold=prep.da_threshold,
        rg_patches=prep.range_patches,
        az_patches=prep.azimuth_patches,
        rg_overlap=prep.range_overlap,
        az_overlap=prep.azimuth_overlap,
        command=str(PREP_COMMAND),
        workdir=config.stamps_dir,
        log_path=config.log_dir / "mt_prep_snap.log",
        env=stamps_environment(),
    )
    logger.info("mt_prep_snap created %s (log: %s)", ", ".join(result["patch_dirs"]), result["log_path"])

    reference_par = config.stamps_dir / "rslc" / f"{stack.reference_date}.rslc.par"
    wavelength, heading = geometry_from_rslc_par(reference_par)
    parameters = build_parameters(prep.parameters, wavelength, heading)
    parms_file = write_parms_mat(config.stamps_dir, parameters)
    logger.info("Wrote %s (lambda %.5f m, heading %.2f deg, %d overrides from the config)",
                parms_file, wavelength, heading, len(prep.parameters))
