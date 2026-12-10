"""SNAP step: coregistration, interferograms and StaMPS export, run through sarpyx.

This follows sarpyx's SNAP2StaMPS recipe (``sarpyx.pipelines.double_product.snap2stamps``,
the Python form of the SNAP2StaMPS graphs), written out step by step so it is
easy to follow, and so the reference date is prepared only once. For every
secondary date:

    1. assemble a multi-burst SAFE from the CDSE burst zips      (phidown, safe_assembly.py)
    2. TOPSAR-Split + Apply-Orbit-File                            (one SNAP graph, sarpyx run_graph)
    3. Back-Geocoding + Enhanced Spectral Diversity (ESD)         coregistration on the reference
    4. Interferogram with the flat-earth phase removed
    5. TOPSAR-Deburst of the interferogram and of the coregistered SLCs
    6. Subset of both to the (buffered) AOI
    7. TopoPhaseRemoval on the AOI interferogram                  + elevation and lat/lon bands
    8. StampsExport into a per-date folder, then moved into the common StaMPS folder

The reference date only gets steps 1-2. Secondary dates run in parallel, each
in its own process with its own log (``snap/dates/<date>/snap.log``).

Deviations from sarpyx's recipe (sarpyx 1.0.1), on purpose:
- Topographic phase: the recipe computes the interferogram without
  ``subtract_topographic_phase`` and has no TopoPhaseRemoval step, so the
  exported phase would still contain the topography. StaMPS expects
  differential interferograms (as SNAP2StaMPS produces them), so it is removed
  here, as in SNAP2StaMPS by TopoPhaseRemoval after the deburst, and only on the
  AOI subset (cheap even with a 5 m DSM).
- Lat/lon: the StaMPS export needs the orthorectified (DEM-based) lat/lon of
  every pixel. They come from TopoPhaseRemoval (``outputLatLonBands``); the
  recipe's extra BandMaths step would take the ellipsoid geocoding instead,
  which is off by tens of metres for elevated points, so it is not used.
- DEM: Back-Geocoding reads a copy of the DEM cropped to the reference footprint
  and averaged to at most 30 m, TopoPhaseRemoval a full-resolution copy of the
  AOI (``snap/dem/``, see dem_crop.py), so a large city DSM stays fast.

Finished dates are marked with a ``done`` file, so an interrupted run continues
where it stopped.
"""

import contextlib
import logging
import multiprocessing
import os
import shutil
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass, replace
from pathlib import Path
from xml.sax.saxutils import escape

from .aoi import buffered_aoi_wkt
from .bursts import build_stack, write_stack_table
from .aoi import buffered_bbox
from .dem_crop import CROPPED_DEM_FOLDER, coregistration_dem, ensure_egm96_grid, topography_dem
from .safe_assembly import assemble_safe, remove_safe
from .snap_orbits import link_orbit_files
from .storage import check_free_space, log_storage

logger = logging.getLogger(__name__)

REFERENCE_FOLDER = "reference"
DATES_FOLDER = "dates"
DONE_MARKER = "done"
ORBIT_TYPE = "Sentinel Precise (Auto Download)"  # finds the linked local files first
ORBIT_POLY_DEGREE = 3  # SNAP default
FIRST_BURST_INDEX = 1   # the assembled SAFE contains only the configured bursts,
LAST_BURST_INDEX = 9999  # so the split keeps all of them
EXPORT_SUBFOLDERS = ("rslc", "diff0", "geo", "dem")
# "spawn" starts each worker as a fresh Python process. Python 3.14's Linux default
# ("forkserver") needs a Unix socket, which sandboxed shells may forbid.
WORKER_START_METHOD = "spawn"


class SnapError(RuntimeError):
    """Raised when a SNAP operator fails or its output lacks what StaMPS needs."""


@dataclass(frozen=True)
class SnapSettings:
    """Everything a worker process needs to process one date (must be picklable)."""

    gpt: str
    memory: str
    threads: int
    cache_size: str
    timeout_seconds: int
    snap_userdir: str
    java_tmp_dir: str
    swath: str
    polarization: str
    esd: bool
    dem_file: str             # Back-Geocoding (coarse copy, whole swath)
    topography_dem_file: str  # TopoPhaseRemoval (full resolution, AOI only)
    dem_no_data_value: float
    aoi_wkt: str
    keep_intermediate: bool


def _gpt(product, outdir, settings):
    """Return a sarpyx GPT engine for ``product`` writing into ``outdir``."""
    from sarpyx.snapflow.engine import GPT  # imported here: only the SNAP step needs sarpyx

    return GPT(
        product=product,
        outdir=outdir,
        format="BEAM-DIMAP",
        gpt_path=settings.gpt,
        memory=settings.memory,
        parallelism=settings.threads,
        cache_size=settings.cache_size,
        timeout=settings.timeout_seconds,
        snap_userdir=settings.snap_userdir,
    )


def _require(result, gpt, label):
    """Return the output path of a sarpyx GPT call, or raise ``SnapError`` if it failed."""
    if result is None:
        raise SnapError(f"{label} failed: {gpt.last_error_summary()}")
    return Path(result)


def _prepare_java_environment(settings):
    """Point Java's temporary folder into the run folder (SNAP writes temp files there).

    sarpyx starts gpt through the shell with this process' environment, and the
    JVM reads ``JAVA_TOOL_OPTIONS`` itself, so this reaches every gpt call.
    """
    Path(settings.java_tmp_dir).mkdir(parents=True, exist_ok=True)
    os.environ["JAVA_TOOL_OPTIONS"] = f"-Djava.io.tmpdir={settings.java_tmp_dir}"


def split_orbit_graph(safe_path, output_path, swath, polarization):
    """Return the SNAP graph XML: Read -> TOPSAR-Split -> Apply-Orbit-File -> Write (BEAM-DIMAP).

    Why a graph instead of sarpyx's ``topsar_split``: the SAFE assembled by phidown
    contains only one swath, and TOPSAR-Split rejects such products ("Source
    product should be multi sub-swath SLC burst product") unless SNAP 14's
    ``enableSingleSwathMode`` is set. sarpyx 1.0.1 does not offer that option, so
    the graph is run with sarpyx's public ``run_graph``. Running both operators in
    one graph also saves writing the split product to disk.
    """
    return f"""<graph id="split-orbit">
  <version>1.0</version>
  <node id="Read">
    <operator>Read</operator>
    <sources/>
    <parameters><file>{escape(Path(safe_path).as_posix())}</file></parameters>
  </node>
  <node id="Split">
    <operator>TOPSAR-Split</operator>
    <sources><sourceProduct refid="Read"/></sources>
    <parameters>
      <subswath>{swath}</subswath>
      <selectedPolarisations>{polarization}</selectedPolarisations>
      <firstBurstIndex>{FIRST_BURST_INDEX}</firstBurstIndex>
      <lastBurstIndex>{LAST_BURST_INDEX}</lastBurstIndex>
      <enableSingleSwathMode>true</enableSingleSwathMode>
    </parameters>
  </node>
  <node id="Orbit">
    <operator>Apply-Orbit-File</operator>
    <sources><sourceProduct refid="Split"/></sources>
    <parameters>
      <orbitType>{ORBIT_TYPE}</orbitType>
      <polyDegree>{ORBIT_POLY_DEGREE}</polyDegree>
      <continueOnFail>false</continueOnFail>
    </parameters>
  </node>
  <node id="Write">
    <operator>Write</operator>
    <sources><sourceProduct refid="Orbit"/></sources>
    <parameters>
      <file>{escape(Path(output_path).as_posix())}</file>
      <formatName>BEAM-DIMAP</formatName>
    </parameters>
  </node>
</graph>
"""


def split_and_apply_orbit(safe_path, outdir, date, settings):
    """TOPSAR-Split (swath, polarization, all bursts) and Apply-Orbit-File; return the orbit product."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    output_path = outdir / f"{date}_orb.dim"
    graph_path = outdir / f"{date}_split_orbit_graph.xml"
    graph_path.write_text(split_orbit_graph(safe_path, output_path, settings.swath, settings.polarization))
    gpt = _gpt(safe_path, outdir, settings)
    return _require(gpt.run_graph(graph_path, output_path), gpt, "TOPSAR-Split + Apply-Orbit-File")


def coregister(reference_product, secondary_product, outdir, pair_name, settings):
    """Back-Geocoding (+ ESD) of the secondary onto the reference; return the coregistered product."""
    gpt = _gpt(reference_product, outdir, settings)
    result = gpt.topsar_coregistration(
        master_product=reference_product,
        slave_product=secondary_product,
        use_esd=settings.esd,
        dem_name="External DEM",
        external_dem_file=settings.dem_file,
        external_dem_no_data_value=settings.dem_no_data_value,
        output_name=f"{pair_name}_coreg",
    )
    return _require(result, gpt, "Back-Geocoding/ESD")


def flat_earth_interferogram(coreg_product, outdir, pair_name, settings):
    """Interferogram with the flat-earth phase removed (the topography follows on the AOI)."""
    gpt = _gpt(coreg_product, outdir, settings)
    result = gpt.interferogram(
        subtract_flat_earth_phase=True,
        subtract_topographic_phase=False,
        include_coherence=False,            # StaMPS does not use SNAP's coherence
        output_name=f"{pair_name}_ifg",
    )
    return _require(result, gpt, "Interferogram")


def remove_topographic_phase(ifg_product, outdir, name, settings):
    """TopoPhaseRemoval with the full-resolution DEM, plus elevation and lat/lon bands for StaMPS."""
    gpt = _gpt(ifg_product, outdir, settings)
    result = gpt.topo_phase_removal(
        dem_name="External DEM",
        external_dem_file=settings.topography_dem_file,
        external_dem_no_data_value=settings.dem_no_data_value,
        output_elevation_band=True,
        output_lat_lon_bands=True,
        output_name=name,
    )
    return _require(result, gpt, "TopoPhaseRemoval")


def deburst(product, outdir, name, settings):
    """TOPSAR-Deburst: join the bursts into one continuous image; return the product."""
    gpt = _gpt(product, outdir, settings)
    return _require(gpt.deburst(pols=[settings.polarization], output_name=name), gpt, "TOPSAR-Deburst")


def subset_to_aoi(product, outdir, name, settings):
    """Cut a product to the buffered AOI (metadata kept, as StampsExport needs it)."""
    gpt = _gpt(product, outdir, settings)
    return _require(gpt.subset(geo_region=settings.aoi_wkt, copy_metadata=True, output_name=name),
                    gpt, "Subset")


def check_stamps_bands(ifg_product):
    """Make sure the interferogram has the bands StampsExport needs.

    Raises
    ------
    SnapError
        If the phase, elevation or orthorectified lat/lon bands are missing.
    """
    from sarpyx.snapflow.dimap import materialized_band_names, spectral_band_names

    names = {name.lower() for name in set(spectral_band_names(ifg_product)) | set(materialized_band_names(ifg_product))}
    missing = []
    if not any(name.startswith("phase_ifg") for name in names):
        missing.append("Phase_ifg_*")
    if not any(name == "elevation" or name.startswith("elevation_") for name in names):
        missing.append("elevation")
    if not any("orthorectifiedlat" in name for name in names):
        missing.append("orthorectifiedLat")
    if not any("orthorectifiedlon" in name for name in names):
        missing.append("orthorectifiedLon")
    if missing:
        raise SnapError(f"{ifg_product} lacks band(s) needed by StampsExport: {', '.join(missing)}; "
                        f"bands present: {sorted(names)}")


def export_for_stamps(coreg_product, ifg_product, export_dir, settings):
    """Run SNAP's StampsExport (PSI format) for one coregistered/interferogram pair."""
    gpt = _gpt(coreg_product, export_dir, settings)
    result = gpt.stamps_export_pair(coreg_product=coreg_product, ifg_product=ifg_product,
                                    target_folder=export_dir, psi_format=True, output_name="stamps_export")
    return _require(result, gpt, "StampsExport")


def prepare_reference(burst_zips, reference_date, reference_dir, settings):
    """Assemble, split and orbit-correct the reference date once; return its orbit product.

    An existing reference product is reused (marked done).
    """
    reference_dir = Path(reference_dir)
    product = reference_dir / f"{reference_date}_orb.dim"
    if (reference_dir / DONE_MARKER).exists() and product.exists():
        logger.info("Reference product exists: %s", product)
        return product
    _prepare_java_environment(settings)
    safe = assemble_safe(burst_zips, reference_dir / "safe")
    product = split_and_apply_orbit(safe, reference_dir, reference_date, settings)
    remove_safe(safe)
    (reference_dir / DONE_MARKER).write_text(str(product) + "\n")
    return product


def process_secondary_date(date, burst_zips, reference_product, reference_date, date_dir, settings):
    """Run steps 1-7 for one secondary date; return the folder with its StaMPS export.

    Runs in a worker process. sarpyx prints gpt's output to stdout, so stdout and
    stderr of this process go to ``<date_dir>/snap.log``.
    """
    date_dir = Path(date_dir)
    date_dir.mkdir(parents=True, exist_ok=True)
    pair = f"{reference_date}_{date}"
    export_dir = date_dir / "export"
    start = time.time()
    with open(date_dir / "snap.log", "a") as log, contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
        _prepare_java_environment(settings)
        work = date_dir / "work"
        safe = assemble_safe(burst_zips, work / "safe")
        secondary = split_and_apply_orbit(safe, work, date, settings)
        remove_safe(safe)
        coreg = coregister(reference_product, secondary, work, pair, settings)
        ifg = flat_earth_interferogram(coreg, work, pair, settings)
        ifg_debursted = deburst(ifg, work, f"{pair}_ifg_deb", settings)
        coreg_debursted = deburst(coreg, work, f"{pair}_coreg_deb", settings)
        ifg_subset = subset_to_aoi(ifg_debursted, work, f"{pair}_ifg_subset", settings)
        coreg_aoi = subset_to_aoi(coreg_debursted, work, f"{pair}_coreg_aoi", settings)
        ifg_aoi = remove_topographic_phase(ifg_subset, work, f"{pair}_ifg_aoi", settings)
        check_stamps_bands(ifg_aoi)
        shutil.rmtree(export_dir, ignore_errors=True)  # a half-written export of an earlier attempt
        export_for_stamps(coreg_aoi, ifg_aoi, export_dir, settings)
        if not settings.keep_intermediate:
            shutil.rmtree(work, ignore_errors=True)
        print(f"Finished {date} in {time.time() - start:.0f} s")
    return export_dir


def move_export_into_stamps_dir(export_dir, stamps_dir, secondary_date):
    """Move one date's StaMPS export into the common StaMPS folder.

    Files of the secondary date (its ``.rslc`` and ``.diff`` with their ``.par``/``.base``)
    are always replaced. Files of the reference geometry (reference ``.rslc``,
    ``geo/``, ``dem/``) are the same for every pair and are only moved the first time.

    Returns
    -------
    int
        Number of files moved.
    """
    export_dir, stamps_dir = Path(export_dir), Path(stamps_dir)
    moved = 0
    for subfolder in EXPORT_SUBFOLDERS:
        for source in sorted((export_dir / subfolder).glob("*")):
            target = stamps_dir / subfolder / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            if secondary_date in source.name or not target.exists():
                shutil.move(str(source), str(target))
                moved += 1
    return moved


def _dem_no_data_value(dem_file):
    """Return the no-data value of the DEM file (0 if it has none), for SNAP's external DEM options."""
    from osgeo import gdal

    gdal.UseExceptions()
    # Keep the dataset in a variable: a band of an already garbage-collected
    # dataset is invalid in GDAL's Python bindings.
    dataset = gdal.Open(str(dem_file))
    value = dataset.GetRasterBand(1).GetNoDataValue()
    return 0.0 if value is None else float(value)


def build_settings(config):
    """Collect the worker settings from the pipeline config."""
    snap_userdir = config.snap_dir / "snap_userdir"
    if config.paths.dem_vertical_datum == "egm2008":
        # SNAP always adds its EGM96 geoid (dem_crop.py); EGM2008 and EGM96 differ by a
        # few decimetres around Vienna, which StaMPS absorbs in its DEM error estimate.
        logger.info("SNAP treats the EGM2008 heights of the DEM as EGM96 heights (difference: decimetres)")
    return SnapSettings(
        gpt=str(config.snap.gpt),
        memory=config.snap.memory,
        threads=config.snap.threads,
        cache_size=config.snap.cache_size,
        timeout_seconds=config.snap.timeout_seconds,
        snap_userdir=str(snap_userdir),
        java_tmp_dir=str(config.snap_dir / "java_tmp"),
        swath=config.stack.swath,
        polarization=config.stack.polarization,
        esd=config.snap.esd,
        # Both are replaced by the cropped copies once the reference product exists (run_snap).
        dem_file=str(config.paths.dem_file),
        topography_dem_file=str(config.paths.dem_file),
        dem_no_data_value=_dem_no_data_value(config.paths.dem_file),
        aoi_wkt=buffered_aoi_wkt(config.aoi),
        keep_intermediate=config.snap.keep_intermediate,
    )


def run_snap(config):
    """Pipeline step 'snap': process every secondary date of the stack and fill the StaMPS folder.

    Raises
    ------
    FileNotFoundError
        If SNAP's gpt is not found.
    SnapError
        If any date failed (the others are finished; their dates are listed in the log).
    """
    if not Path(config.snap.gpt).exists():
        raise FileNotFoundError(f"SNAP gpt not found: {config.snap.gpt} (config: snap.gpt)")
    stack = build_stack(config)
    write_stack_table(stack, config.paths.work_dir / "stack.csv")
    settings = build_settings(config)
    link_orbit_files(config.paths.orbit_dir, settings.snap_userdir, stack.dates)
    logger.info("AOI subset (buffered): %s", settings.aoi_wkt)

    check_free_space(config.paths.work_dir, config.storage.min_free_gb, "preparing the reference date")
    reference_product = prepare_reference(stack.zips_by_date[stack.reference_date], stack.reference_date,
                                          config.snap_dir / REFERENCE_FOLDER, settings)
    # The reference needs no DEM (split + orbit only). The pairs get two copies of the
    # DEM (see dem_crop.py): a coarse one of the swath and a full-resolution one of the AOI.
    # SNAP adds the EGM96 geoid to both copies, so ellipsoid heights become geoid heights first.
    south, north, west, east = buffered_bbox(config.aoi)
    dem_dir = config.snap_dir / CROPPED_DEM_FOLDER
    geoid_grid = (ensure_egm96_grid(settings.snap_userdir)
                  if config.paths.dem_vertical_datum == "ellipsoid" else None)
    settings = replace(
        settings,
        dem_file=str(coregistration_dem(config.paths.dem_file, reference_product, dem_dir, geoid_grid)),
        topography_dem_file=str(topography_dem(config.paths.dem_file, (west, south, east, north), dem_dir,
                                               geoid_grid)),
    )

    dates_dir = config.snap_dir / DATES_FOLDER
    todo = [date for date in stack.secondary_dates if not (dates_dir / date / DONE_MARKER).exists()]
    logger.info("%d of %d secondary dates to process (%d already done), %d at a time",
                len(todo), len(stack.secondary_dates), len(stack.secondary_dates) - len(todo),
                config.snap.parallel_pairs)
    failed = {}
    waiting = list(todo)
    running = {}
    finished = 0
    with ProcessPoolExecutor(max_workers=config.snap.parallel_pairs,
                             mp_context=multiprocessing.get_context(WORKER_START_METHOD)) as pool:
        while waiting or running:
            # Start new dates only while a slot is free, and only with enough disk space:
            # dates that are already running still finish.
            while waiting and len(running) < config.snap.parallel_pairs:
                date = waiting.pop(0)
                check_free_space(config.paths.work_dir, config.storage.min_free_gb, f"processing {date}")
                running[pool.submit(process_secondary_date, date, stack.zips_by_date[date], reference_product,
                                    stack.reference_date, dates_dir / date, settings)] = date
            done, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                date = running.pop(future)
                finished += 1
                try:
                    export_dir = future.result()
                except Exception as error:  # one bad date must not stop the others
                    failed[date] = str(error).splitlines()[0] if str(error) else type(error).__name__
                    logger.error("[%d/%d] %s failed: %s (log: %s)", finished, len(todo), date, failed[date],
                                 dates_dir / date / "snap.log")
                    continue
                moved = move_export_into_stamps_dir(export_dir, config.stamps_dir, date)
                shutil.rmtree(export_dir, ignore_errors=True)
                (dates_dir / date / DONE_MARKER).write_text(f"{moved} files exported\n")
                logger.info("[%d/%d] %s exported", finished, len(todo), date)
                if finished % 10 == 0:
                    log_storage(config.paths.work_dir, config.log_dir, f"snap ({finished}/{len(todo)} dates)")

    if failed:
        raise SnapError(
            f"{len(failed)} date(s) failed: {', '.join(sorted(failed))}. Rerun the step to retry them, "
            "or add them to stack.exclude_dates. Details in snap/dates/<date>/snap.log"
        )
