# SNAP-StaMPS: persistent scatterer InSAR with ESA Phi-lab tools

A Sentinel-1 persistent scatterer (PS) InSAR pipeline for Vienna, built the
classic **SNAP → StaMPS** way, but only with tools that run without MATLAB and
that are developed at ESA's Φ-lab:

| Tool | Version | Role in the pipeline |
| --- | --- | --- |
| [phidown](https://github.com/ESA-PhiLab/phidown) | 0.1.33 | joins CDSE single-burst products into multi-burst SAFEs; optional download of missing bursts |
| [sarpyx](https://github.com/ESA-PhiLab/sarpyx) | 1.0.1 | drives ESA SNAP's `gpt`: split, orbits, back-geocoding + ESD, interferograms, subset, StaMPS export |
| [ESA SNAP](https://step.esa.int) | 14.0 | the actual SAR processing (installed separately) |
| [StaMPS](https://github.com/dbekaert/StaMPS) `mt_prep_snap` | 4.1-beta | PS candidate selection (original C++/csh tools, **no MATLAB**) |
| [pystamps](https://github.com/ESA-PhiLab/pystamps) (`pystamps-insar`) | 0.1.2 | StaMPS steps 1–8 in Python/Rust (**no MATLAB**) |

The results (PS points with velocity and displacement time series) are exported
as GeoParquet and compared with the European Ground Motion Service (EGMS).

The project is also a test: are these ESA tools a maintainable alternative to
the ISCE2/dolphin/MintPy pipeline (`isce2-dolphin-minpty`) after the project?
Findings about the tools are collected in [Known issues of the ESA tools](#known-issues-of-the-esa-tools).

Data downloads are optional: the pipeline expects CDSE burst zips, precise
orbit files and a DEM to exist already (for Vienna they are in
`InSAR_pipeline_new/data`).

## Installation

Three parts: ESA SNAP, the conda environment, and the StaMPS C++ tools.

```bash
# 1) ESA SNAP 14 (Sentinel toolboxes), unattended install into ~/esa-snap14 (~2 GB)
cd ~
wget https://download.esa.int/step/snap/14.0/installers/esa-snap_sentinel_linux-14.0.0.sh
bash esa-snap_sentinel_linux-14.0.0.sh -q -dir $HOME/esa-snap14
$HOME/esa-snap14/bin/snap --nosplash --nogui --modules --update-all   # optional: latest SNAP 14 patches
$HOME/esa-snap14/bin/gpt -h | head -3                                 # check

# 2) conda environment (Python 3.14, sarpyx, phidown, pystamps-insar, tcsh, gawk, snaphu, triangle)
cd SNAP-StaMPS
mamba env create -f environment.yml
conda activate snap-stamps

# 3) StaMPS C++ tools for mt_prep_snap (downloaded at a fixed commit into third_party/StaMPS)
bash scripts/install_stamps_tools.sh
```

Notes:
- Python 3.14, because `pystamps-insar` 0.1.2 ships its compiled (Rust) wheel
  only for 3.14; other versions would need a Rust toolchain.
- The PyPI package `pystamps` is an unrelated 2017 project. The ESA tool is `pystamps-insar`.
- `scripts/install_stamps_tools.sh` builds `calamp`, `selpsc_patch`, `psclonlat`,
  `pscdem`, `pscphase` with `g++`/`make` and points the two csh scripts used
  (`mt_prep_snap`, `mt_extract_cands`) at the `tcsh` of the conda environment
  (instead of `/bin/csh`, which would need `sudo apt install tcsh`).
- Environment variables: only for the optional download step, `CDSE_USERNAME`
  and `CDSE_PASSWORD` (Copernicus Data Space account).
- Internet: SNAP downloads its EGM96 geoid grid (`ww15mgh_b.zip`, 2.6 MB) from
  `step.esa.int` on the first run into `<work_dir>/snap/snap_userdir/auxdata/dem/egm96/`.
  On a machine without internet, copy the file there before the SNAP step.

## How to run

```bash
conda activate snap-stamps
python -m snap_stamps run config/smoke_asc073.yaml                 # all steps
python -m snap_stamps run config/vienna_asc073_2020_2024.yaml --steps prep stamps export compare
```

Steps (in this order; `--steps` selects some of them):

| Step | What it does | Main output |
| --- | --- | --- |
| `download` | only with `download.enabled: true`: downloads bursts missing locally (phidown) | burst zips in `paths.burst_dir` |
| `snap` | per date: assemble SAFE, split + orbit, coregistration (ESD), interferogram, deburst, subset, StaMPS export | `stamps/rslc`, `diff0`, `geo`, `dem` |
| `prep` | StaMPS `mt_prep_snap`: PS candidates | `stamps/PATCH_*` |
| `stamps` | writes `parms.mat` from the config, then pystamps: StaMPS steps 1–8 | `stamps/parms.mat`, `stamps/*.mat` |
| `export` | PS points with velocity and time series | `results/ps_points.parquet` |
| `compare` | velocity comparison with EGMS (if `comparison.egms_file` is set) | `results/egms_comparison.json/.png` |

The `snap` step is restartable: finished dates are marked (`snap/dates/<date>/done`)
and skipped on the next run; a failed date does not stop the others.

The `stamps` step works like StaMPS' `stamps(start, end)`: steps from
`pystamps.start_step` to `end_step` are always recomputed (pystamps on its own
would skip a step whose output file exists). To try other StaMPS parameters, e.g.
for the unwrapping, change `stamps.parameters`, set `pystamps.start_step: 6` and
run `--steps stamps export compare`; the candidate selection (`prep`) is kept.

### Looking at the results in the InSAR viewer

The [InSAR_viewer](../InSAR_viewer) repository shows `results/ps_points.parquet`
on a map, with the time series of a clicked point. It recognises the file
(schema `snap-stamps`: colour by `velocity_mm_yr`, units mm and mm/yr). Every run
writes a file with the same name, so give each one its own dataset name
(`<sensor>_<direction>_<track>_<swath>_<pol>_<first date>_<last date>_<area>_snap_stamps`):

```bash
conda activate insar-viewer
cd ../InSAR_viewer
python -m insar_viewer.prepare_cache \
    ../SNAP-StaMPS/runs/vienna_asc073_2020_2024/results/ps_points.parquet \
    --name S1_ASC_073_IW1_VV_20200106_20241228_vienna_snap_stamps
python -m insar_viewer.server        # then open http://127.0.0.1:8000
```

After a rerun of the pipeline, rebuild the dataset with `--overwrite`.

### Configuration

One YAML file per run. `config/example.yaml` documents every option. Main sections:

- `paths`: burst zips, orbits, DEM (`dem_vertical_datum` is required:
  `egm2008`/`egm96` → SNAP applies its EGM96 geoid, `ellipsoid` → none), work folder.
- `aoi`: `bbox` [south, north, west, east] or a vector `file`, plus `buffer_m`.
- `stack`: swath, consecutive burst IDs (≥ 2 for ESD), polarization, period,
  optional reference date (default: date nearest the middle of the period), excluded dates.
- `snap`: path to `gpt`, memory/threads/cache per gpt call, dates in parallel, ESD on/off.
- `stamps`: amplitude dispersion threshold, patches (the memory of StaMPS steps 1–4 grows
  with the PS per patch × interferograms), StaMPS parameters by StaMPS name.
- `pystamps`: step range (steps from `start_step` on are recomputed), `native` (Rust) or
  `python` kernels, kernel threads (`cpu_workers`), patches at the same time in step 3
  (`parallel_patches`) and a memory limit (`memory_limit_gb`, default 75 % of the RAM;
  a step that needs more stops with an error).
- `comparison`: EGMS file and column, grid size, alignment settings.
- `storage`: minimum free disk space before a new SNAP date starts.

Configs in `config/`:
- `smoke_asc073.yaml`: 5 dates (January 2020), only to check that every step runs.
- `vienna_asc073_2020_2024.yaml`: 208 dates of track 73 (2020–2024), central Vienna, compared with EGMS L2A 073 2020–2024.

### Tests

```bash
conda activate snap-stamps
python -m pytest tests
```

The unit tests need neither SNAP nor long runs. One test merges two real
Vienna bursts if the data folder exists (skipped otherwise).

## Project structure

```
SNAP-StaMPS/
├── CLAUDE.md                     working rules for Claude Code
├── README.md                     this file
├── environment.yml               conda environment 'snap-stamps'
├── config/                       run configurations (example + Vienna runs)
├── scripts/
│   └── install_stamps_tools.sh   builds the StaMPS C++ tools into third_party/StaMPS
├── snap_stamps/                  the pipeline package
│   ├── __main__.py               command line: python -m snap_stamps run <config>
│   ├── config.py                 YAML config -> dataclasses, validation
│   ├── aoi.py                    AOI bbox, buffer, WKT
│   ├── bursts.py                 finds burst zips, complete dates, reference date
│   ├── burst_download.py         step 'download' (phidown, optional)
│   ├── safe_assembly.py          bursts of one date -> one SAFE (phidown + burstId workaround)
│   ├── snap_orbits.py            links local orbit files into SNAP's auxdata layout
│   ├── snap_processing.py        step 'snap' (sarpyx / SNAP gpt, split+orbit graph)
│   ├── stamps_parameters.py      StaMPS default parameters -> parms.mat (replaces MATLAB)
│   ├── stamps_prep.py            step 'prep' (mt_prep_snap via sarpyx)
│   ├── pystamps_step.py          step 'stamps' (parms.mat, pystamps steps 1-8)
│   ├── ps_export.py              step 'export' (GeoParquet points)
│   ├── egms_comparison.py        step 'compare' (EGMS)
│   ├── storage.py                disk space guard and storage log
│   ├── shell.py                  runs external programs with logging
│   └── versions.py               versions.json of every run
├── tests/                        pytest unit tests (one test_<module>.py per module)
├── third_party/StaMPS/           (not in git) StaMPS checkout with the built tools
└── runs/                         (not in git) one folder per run
```

A run folder (`paths.work_dir`) contains:

```
runs/<name>/
├── pipeline_config.yaml   copy of the config used
├── stack.csv              dates, reference date and burst zips
├── logs/                  pipeline.log, storage.csv, versions.json, mt_prep_snap.log, pystamps.log
├── snap/
│   ├── snap_userdir/      SNAP's user folder for this run (linked orbit files, EGM96 grid)
│   ├── reference/         reference date after split + orbit (kept)
│   └── dates/<date>/      per-date work folder and snap.log (products deleted after export)
├── stamps/                StaMPS dataset: rslc/ diff0/ geo/ dem/ (SNAP export), PATCH_*/, *.mat
├── pystamps_home/         HOME of the pystamps process (its cache, see known issue 10)
└── results/               ps_points.parquet, egms_comparison.json/.png
```

## How it works

```
CDSE burst zips ─► phidown merge ─► SNAP (via sarpyx) ─► StaMPS export ─► mt_prep_snap ─► pystamps 1-8 ─► export ─► EGMS comparison
 (1 burst each)    (2-burst SAFE)   split, orbit, ESD,   rslc/ diff0/      PS candidates    PS selection,    GeoParquet
                                    interferogram,       geo/ dem/         (amplitude       unwrapping,
                                    deburst, subset                        dispersion)      DEM error
```

1. **Bursts → SAFE.** CDSE delivers one zip per burst. SNAP's TOPS operators,
   and ESD in particular, need a normal SLC product with neighbouring bursts
   (ESD measures the azimuth misregistration in the burst overlap). phidown's
   `merge_burst_safes` builds that SAFE for each date.
2. **SNAP (sarpyx).** Single-reference stack, as StaMPS PS needs: every
   secondary date is coregistered to the reference date with back-geocoding
   (orbits + DEM) and ESD, the interferogram is formed with flat-earth and
   topographic phase removed, both products are debursted and cut to the AOI,
   and SNAP's `StampsExport` writes them in StaMPS' format. Dates run in parallel.
3. **PS candidates (`mt_prep_snap`).** Pixels with low amplitude dispersion
   (std/mean of the calibrated amplitude over time < 0.4) become candidates;
   their phase, lon/lat and DEM height are extracted.
4. **StaMPS steps 1–8 (pystamps).** Phase noise estimation and PS selection
   (steps 2–4), merging of patches (5), 3-D unwrapping with SNAPHU (6),
   estimation of the DEM/look-angle error (7) and the mean velocity (8).
   The StaMPS parameters are StaMPS' own defaults plus the overrides in
   `stamps.parameters`, written to `parms.mat` by `stamps_parameters.py` at the
   start of the `stamps` step (StaMPS would call MATLAB for that).
5. **Export.** StaMPS' "v-do" product: unwrapped phase minus DEM-error phase,
   minus a plane per interferogram, referenced to the mean of all PS, in mm
   (positive = towards the satellite, as in EGMS).
6. **EGMS comparison.** Same method as the ADUCAT validation: 40 m cells in
   EPSG:31256, alignment on commonly stable cells, RMSE/NMAD/correlation.

## Known issues of the ESA tools

Found while building this pipeline; each is worked around here and should be reported upstream.

1. **phidown 0.1.33 – old bursts cannot be merged.** `merge_burst_safes` needs the
   `<burstId>` element in each burst's annotation. Products processed with the
   Sentinel-1 IPF before 3.40 (in the Vienna data: 2020 and most of 2021) do not
   have it, and phidown stops with "Missing burstId in burst metadata".
   *Workaround:* `safe_assembly.py` extracts the zips to a temporary folder and
   adds the burst ID from the CDSE file name.
2. **sarpyx 1.0.1 – SNAP2StaMPS recipe keeps the topographic phase.**
   `pipelines/double_product/snap2stamps.py` forms the interferogram without
   `subtract_topographic_phase` and has no TopoPhaseRemoval step, so the
   exported "differential" interferograms would still contain the topography.
   *Workaround:* the steps are written out in `snap_processing.py` with
   `subtract_topographic_phase=True`.
3. **sarpyx 1.0.1 – lat/lon bands for StaMPS (to be verified).** The recipe adds
   `orthorectifiedLat/Lon` with a BandMaths step from the product's `latitude`/`longitude`
   tie-point grids, i.e. interpolated from the coarse annotation geolocation grid
   instead of computed per pixel with the DEM. *Approach here:* the interferogram
   operator's own orthorectified lat/lon (`outputLatLon`) are used; the smoke
   test will show how large the difference is.
4. **pystamps 0.1.2 – defaults differ from StaMPS** when `parms.mat` is missing
   (e.g. PERCENT instead of DENSITY selection, `weed_neighbours` 'y' instead of 'n').
   *Workaround:* `parms.mat` with StaMPS' defaults is always written.
5. **pystamps 0.1.2 – step 8 is not StaMPS' step 8.** StaMPS' step 8 estimates
   spatially correlated noise (`scn2.mat`); pystamps' step 8 computes the mean
   velocity (`mean_v.mat`) and an unwrapping noise model. The export therefore
   contains no atmospheric (SCN) correction.
6. **StaMPS `mt_prep_snap` calls MATLAB** once (default parameters); without
   MATLAB this prints "matlab: Command not found" and continues. Harmless here,
   because `parms.mat` is written in Python.
7. **sarpyx 1.0.1 + SNAP 14 – TOPSAR-Split rejects burst SAFEs.** A SAFE merged
   from CDSE bursts contains one swath only. SNAP's TOPSAR-Split refuses it
   ("Source product should be multi sub-swath SLC burst product") unless SNAP 14's
   new option `enableSingleSwathMode` is set, and sarpyx's `topsar_split` has no
   such argument (it was written for SNAP 13). *Workaround:* `snap_processing.py`
   runs Read → TOPSAR-Split (single-swath mode) → Apply-Orbit-File → Write as one
   small graph through sarpyx's public `run_graph`. This also saves writing the
   split product to disk.
8. **sarpyx 1.0.1 – no `externalDEMApplyEGM` for Back-Geocoding.** `topsar_coregistration`
   leaves SNAP's default (apply EGM96), so an external DEM is always read as
   heights above the geoid. Correct for the Copernicus DEM (EGM2008; SNAP only
   knows EGM96, a difference of a few decimetres around Vienna). With an
   ellipsoidal DEM the coregistration heights would be ~45 m too high, which
   moves the coregistration by far less than a pixel; the interferogram step
   sets the option correctly. The pipeline logs a warning in that case.
9. **StaMPS C++ tools – byte swap broken with modern GCC.** In `calamp.c`,
   `selpsc_patch.c` and `selsbc_patch.c` the byte-swap helpers are declared `int`
   but return nothing. GCC 15 at `-O3` then drops the swap, so SNAP's big-endian
   SLCs are read wrongly: `calamp` reports "Mean amplitude = inf" (and 0 for the
   reference), no candidates are selected and `selpsc_patch` crashes.
   *Workaround:* `scripts/install_stamps_tools.sh` declares these helpers `void`
   before compiling. `mt_prep_snap` also needs the variable `STAMPS` (set by the
   pipeline to `third_party/StaMPS`).
10. **pystamps 0.1.2 – fixed cache folder.** Step 2 caches random-phase histograms
    in `~/.cache/pystamps` (`Path.home()`, not configurable).
    *Workaround:* the pipeline runs pystamps with `HOME=<work_dir>/pystamps_home`,
    so the cache stays in the run folder.
11. **SNAP StampsExport – rounded geometry.** The `.rslc.par` files contain the
    pixel spacings rounded to whole metres (`range_pixel_spacing: 2` instead of
    2.33 m) and the same value for near, centre and far range. pystamps uses
    them for the look angle of each pixel; for a small AOI (a few km) the effect
    is negligible. Not worked around.
12. **pystamps 0.1.2 – step 4 (weeding) needs a lot of memory.** The kernel keeps
    several arrays of size edges × interferograms (complex, not in chunks), with
    buffers per thread. One patch of 148k PS × 207 interferograms needed more than
    the 23 GB of the test machine: WSL crashed twice. In addition, pystamps runs
    steps 3–5 for all patches at the same time in separate processes, so patches
    alone do not lower the peak.
    *Workaround:* 2 × 2 StaMPS patches in the Vienna config. The pipeline starts
    pystamps once per group of steps: step 3 (one core and little memory per patch)
    with `pystamps.parallel_patches` patches at once, all other steps with one patch
    at a time (the kernels still use all threads). Every start gets a memory limit
    (`pystamps.memory_limit_gb`, split between the patches running at once), so a
    step that is too large stops with an error instead of crashing the machine.

Not a tool issue, but good to know: Python 3.14 starts worker processes with
"forkserver" by default, which needs a Unix socket; some sandboxes forbid that.
The SNAP step therefore uses the "spawn" start method.

## Results

Machine: WSL2, 16 cores, 23 GB RAM; SNAP 14.0.0, sarpyx 1.0.1, phidown 0.1.33, pystamps-insar 0.1.2.

### Smoke test (`config/smoke_asc073.yaml`, 2026-12-09)

5 dates (2020-01-06 … 2020-01-30, reference 2020-01-18), 2 bursts of IW1, AOI subset 1062 × 517 pixels.

| Step | Runtime | Result |
| --- | --- | --- |
| `snap` | 5 min (reference 5 s; 2.5 min per pair, 2 pairs in parallel) | 4 interferograms; 4.3 GB temporary files per running pair |
| `prep` | < 1 min | 373 669 candidates (68 % of the pixels: with 5 images the amplitude dispersion means little) |
| `stamps` | 4 min (step 3, PS selection: 3 min) | 255 511 PS |
| `export` + `compare` | < 1 min | runs; the velocities of 24 days are noise (EGMS r ≈ 0), as expected |

Run folder after all steps: 0.9 GB.

### 2020–2024 (`config/vienna_asc073_2020_2024.yaml`)

208 dates (2020-01-06 … 2024-12-28, reference 2022-06-30), AOI subset 1073 × 517 pixels.

| Step | Runtime | Result |
| --- | --- | --- |
| `snap` | 5 h 50 min (about 2.6 min per pair, 2 pairs in parallel) | 207 interferograms, no failed date |
| `prep` | 20 s | 147 563 candidates in one patch (27 % of the pixels); with 2 × 2 patches 198 816 incl. overlaps |
| `stamps` | 1 h 53 min (2 × 2 patches, one patch at a time) | 147 231 PS after merging the patches |
| `export` + `compare` | 9 s | EGMS: r 0.73, RMSE 0.78 mm/yr (see below) |

pystamps steps of the `stamps` run (2026-12-10, 2 × 2 patches, still one patch at a time
in step 3, see known issue 12):

| pystamps step | Runtime | Result |
| --- | --- | --- |
| 1–2 (load, phase noise) | 1.5 min per patch | 45 556 … 54 584 candidates per patch |
| 3 (PS selection) | 23–29 min per patch, 1 h 43 min in total | keeps 99.9 % of the candidates |
| 4 (weeding) | about 1 min per patch | keeps 99.8 %; lowest free RAM 10.4 GB (before: WSL crash) |
| 5–8 (merge, unwrapping, SCLA, filtering) | 1 min | 147 231 PS, 208 interferograms |

Step 3 runs on all patches at once from the next run on (`pystamps.parallel_patches`),
which should bring the `stamps` step down to about 40 min.
Steps 3 and 4 keep almost all candidates. That looks suspicious, but fits the data:
with 208 images an amplitude dispersion below 0.4 is a strict pre-selection, and the
temporal coherence of the PS is high (median 0.91, 1st percentile 0.58).

EGMS comparison (EGMS L2A 073 2020–2024, 40 m cells inside the AOI, after removing the
offset between the two reference points):

| Cells used | N | RMSE | NMAD | r | within ±2 mm/yr |
| --- | --- | --- | --- | --- | --- |
| all common cells | 6 415 | 0.78 mm/yr | 0.53 mm/yr | 0.73 | 97 % |
| ≥ 5 points of each dataset | 4 713 | 0.66 mm/yr | 0.48 mm/yr | 0.77 | 98 % |
| ≥ 10 points of each dataset | 2 258 | 0.61 mm/yr | 0.46 mm/yr | 0.78 | 98 % |

Inside the AOI we have 61 987 PS, EGMS has 91 116. In cells where EGMS shows more than
about 2 mm/yr of subsidence, our velocities are smaller (points above the 1:1 line in
`results/egms_comparison.png`). TODO: find out whether this comes from the spatial
filtering of pystamps step 8 or from the different processing.

Time per SNAP pair (2 pairs in parallel): SAFE assembly 4 s, split + orbit 5 s,
Back-Geocoding + ESD 82 s, interferogram 43 s, deburst + subset 16 s, StampsExport 7 s.
Run folder: 2.5 GB after `prep`, 8.1 GB after all steps (`stamps/` 7.0 GB,
`pystamps_home/` cache 0.5 GB, `snap/` 0.5 GB, `results/` 0.2 GB); the temporary SNAP
products of a running pair (about 4.3 GB) are deleted after each date.
