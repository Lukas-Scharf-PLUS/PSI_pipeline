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
| `prep` | StaMPS `mt_prep_snap`: PS candidates; writes `parms.mat` | `stamps/PATCH_*`, `stamps/parms.mat` |
| `stamps` | pystamps: StaMPS steps 1–8 | `stamps/*.mat` |
| `export` | PS points with velocity and time series | `results/ps_points.parquet` |
| `compare` | velocity comparison with EGMS (if `comparison.egms_file` is set) | `results/egms_comparison.json/.png` |

The `snap` step is restartable: finished dates are marked (`snap/dates/<date>/done`)
and skipped on the next run; a failed date does not stop the others.

### Configuration

One YAML file per run. `config/example.yaml` documents every option. Main sections:

- `paths`: burst zips, orbits, DEM (`dem_vertical_datum` is required:
  `egm2008`/`egm96` → SNAP applies its EGM96 geoid, `ellipsoid` → none), work folder.
- `aoi`: `bbox` [south, north, west, east] or a vector `file`, plus `buffer_m`.
- `stack`: swath, consecutive burst IDs (≥ 2 for ESD), polarization, period,
  optional reference date (default: date nearest the middle of the period), excluded dates.
- `snap`: path to `gpt`, memory/threads/cache per gpt call, dates in parallel, ESD on/off.
- `stamps`: amplitude dispersion threshold, patches, StaMPS parameters by StaMPS name.
- `pystamps`: step range, `native` (Rust) or `python` kernels.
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
│   ├── snap_processing.py        step 'snap' (sarpyx / SNAP gpt)
│   ├── stamps_parameters.py      StaMPS default parameters -> parms.mat (replaces MATLAB)
│   ├── stamps_prep.py            step 'prep' (mt_prep_snap via sarpyx)
│   ├── pystamps_step.py          step 'stamps' (pystamps steps 1-8)
│   ├── ps_export.py              step 'export' (GeoParquet points)
│   ├── egms_comparison.py        step 'compare' (EGMS)
│   ├── storage.py                disk space guard and storage log
│   ├── shell.py                  runs external programs with logging
│   └── versions.py               versions.json of every run
├── tests/                        pytest unit tests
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
│   ├── snap_userdir/      SNAP's user folder for this run (linked orbit files)
│   ├── reference/         reference date after split + orbit (kept)
│   └── dates/<date>/      per-date work folder and snap.log (products deleted after export)
├── stamps/                StaMPS dataset: rslc/ diff0/ geo/ dem/ (SNAP export), PATCH_*/, *.mat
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
   The StaMPS parameters are StaMPS' own defaults, written to `parms.mat` by
   `stamps_parameters.py` (StaMPS would call MATLAB for that).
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

## Results

_To be filled in after the smoke test and the 2020–2024 run (runtime, storage, number of PS, EGMS comparison)._
