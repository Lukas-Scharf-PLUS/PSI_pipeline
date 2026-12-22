# SNAP-StaMPS: persistent scatterer InSAR with ESA Phi-lab tools

A Sentinel-1 persistent scatterer (PS) InSAR pipeline for Vienna, built the
classic **SNAP → StaMPS** way, but only with tools that run without MATLAB and
that are developed at ESA's Φ-lab:

| Tool | Version | Role in the pipeline |
| --- | --- | --- |
| [phidown](https://github.com/ESA-PhiLab/phidown) | 0.1.33 | joins CDSE single-burst products into multi-burst SAFEs; optional download of missing bursts |
| [sarpyx](https://github.com/ESA-PhiLab/sarpyx) | 1.0.1 | drives ESA SNAP's `gpt`: split, orbits, back-geocoding + ESD, interferograms, swath merge, subset, StaMPS export |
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
- Internet: the EGM96 geoid grid of SNAP (`ww15mgh_b.zip`, 2.6 MB) is downloaded from
  `step.esa.int` on the first run into `<work_dir>/snap/snap_userdir/auxdata/dem/egm96/`
  (by the pipeline, for every DEM: SNAP adds EGM96 to every external DEM). If the
  environment variable `SNAP_STAMPS_EGM96_GRID` names a local copy of the file, it is
  copied from there instead (the Docker image does this). On a machine without internet,
  set that variable or copy the file there before the SNAP step.

### Docker image

The image `ghcr.io/lukas-scharf-plus/psi_pipeline` contains all three parts: SNAP 14.0.0 in
`/opt/esa-snap` (so `snap.gpt: /opt/esa-snap/bin/gpt` in a config), the conda environment,
the StaMPS tools in `/app/third_party/StaMPS` and this code in `/app`. GitHub builds it on
every push to `main` (`.github/workflows/docker-image.yml`) and tags it `latest`, `main`
and `sha-<commit>`; a git tag `v<version>` gives the tag `<version>`. The unit tests run
during the build, so an image whose tests fail is never pushed. A pull request is only
built and tested. The ADUCAT_argo repository runs the image on the cloud cluster
(`pipelines/snap_stamps`).

```bash
# all paths of the config inside the container, e.g. the data mounted at /data
docker run --rm -v /path/to/data:/data ghcr.io/lukas-scharf-plus/psi_pipeline:latest \
    run /data/config.yaml --steps snap prep stamps export
```

The container runs as the user `mambauser` (UID 57439), so the mounted folder must be
writable for that user.

Differences to the local installation above:
- **Exact environment.** The conda packages come from `conda-linux-64.lock` (every package
  with its build and MD5), the pip packages from `pip-requirements.lock`, installed with
  `--no-deps` so pip resolves nothing. Both were exported on 2026-12-22 from the
  environment of the whole-Vienna run. In that environment pip replaced conda's
  pandas 3.1.2 by pandas 2.3.3; the image ends up the same. After a change of
  `environment.yml`, create the environment, run the tests and the smoke test, then
  export both files again:
  ```bash
  conda list --explicit --md5 -n snap-stamps > conda-linux-64.lock
  conda list -n snap-stamps | awk '$4 == "pypi" {print $1 "==" $2}' > pip-requirements.lock
  ```
- **SNAP without `--update-all`**, so every build has exactly SNAP 14.0.0. A local
  installation may have newer SNAP 14 modules; `logs/versions.json` records the SNAP version.
- **No downloads at run time**: the EGM96 grid is in the image (`SNAP_STAMPS_EGM96_GRID`).
  Only orbit files missing from `paths.orbit_dir` would be fetched by SNAP.
- **Memory**: in a container the default memory limit of pystamps is 75 % of the
  container's limit, not of the machine's RAM (see `pystamps.memory_limit_gb`).
- **Version record**: the image has no `.git` folder; `versions.json` takes the commit
  from `SNAP_STAMPS_COMMIT`, which the build sets.

What the image redistributes (see also "Notes for redistribution" below):
- ESA SNAP 14.0.0 (GPL-3.0), unchanged, installed by ESA's installer. Its source code is
  published by ESA at https://github.com/senbox-org (snap-engine, microwave-toolbox and
  the other toolboxes, version 14.0.0).
- StaMPS (GPL-3.0): the complete source of the pinned commit, with the patch of
  `scripts/install_stamps_tools.sh`, is in `/app/third_party/StaMPS` (the script in
  `/app/scripts`).
- The licence files of all conda packages are in `/opt/conda/share/licenses/conda-packages/`,
  those of the pip packages in their `.dist-info` folders. The conditions of SNAPHU and
  Triangle (no sale, no commercial products without a licence) apply to the image too.
- This repository has no licence yet (see below): a public image makes the code visible,
  not reusable.

## How to run

```bash
conda activate snap-stamps
python -m snap_stamps run config/smoke_asc073.yaml                 # all steps
python -m snap_stamps run config/vienna_asc073_2020_2024.yaml --steps prep stamps export compare
python -m snap_stamps run config/vienna_asc073_2020_2024_dsm5m.yaml   # same with the 5 m city DSM

# whole Vienna (IW1 + IW2): first the 5-date smoke test, then the 5 years (about a day, see "Whole Vienna")
python -m snap_stamps run config/smoke_asc073_whole.yaml --steps snap prep stamps export
nohup python -m snap_stamps run config/vienna_asc073_2020_2024_whole.yaml > whole_run.log 2>&1 &

# continue a 'stamps' step that stopped (e.g. at the memory limit), keeping the finished patches
python -m snap_stamps run config/vienna_asc073_2020_2024_whole.yaml --steps stamps export compare --resume
```

Steps (in this order; `--steps` selects some of them):

| Step | What it does | Main output |
| --- | --- | --- |
| `download` | only with `download.enabled: true`: downloads bursts missing locally (phidown) | burst zips in `paths.burst_dir` |
| `snap` | per date: assemble SAFE, per swath split + orbit, coregistration (ESD), interferogram, deburst; swath merge, subset, StaMPS export | `stamps/rslc`, `diff0`, `geo`, `dem` |
| `prep` | StaMPS `mt_prep_snap`: PS candidates; optionally deletes the exported images afterwards | `stamps/PATCH_*` |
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
With `--resume` nothing is deleted: pystamps keeps the results of finished steps and
patches and computes only what is missing, e.g. after a step stopped at the memory
limit. The StaMPS parameters of the finished steps must not change in between (a
parameter of a step that has not run yet, e.g. an unwrapping parameter while step 6
is still to come, may). In step 3 the memory limit is then shared only by the
patches that are left.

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

- `paths`: burst zips, orbits, DEM (`dem_vertical_datum` is required: `egm2008`,
  `egm96` or `ellipsoid`), work folder. SNAP always adds its EGM96 geoid to an
  external DEM, so for `ellipsoid` the pipeline first converts its DEM copies to
  EGM96 heights (see "How it works").
  **Check the datum of the DEM file:** a wrong datum makes every height ~45 m wrong
  and moves every point ~66 m along the line of sight (45 m / tan 34°). `cop_dem.tif`
  and the DSMs of `dem_preparation` hold ellipsoid heights. The snap step reads two
  small copies of the DEM (`snap/dem/`), so a large city DSM is fine.
- `aoi`: `bbox` [south, north, west, east] or a vector `file`, plus `buffer_m`.
- `stack`: `swaths` (one sub-swath, e.g. `[IW1]`, or neighbouring ones, e.g. `[IW1, IW2]`,
  which are joined with TOPSAR-Merge), consecutive burst IDs (≥ 2 for ESD; the same IDs
  are used in every swath), polarization, period, optional reference date (default: date
  nearest the middle of the period), excluded dates. The old option `swath: IW1` gives an
  error that names the new one.
- `snap`: path to `gpt`, memory/threads/cache per gpt call, dates in parallel, ESD on/off,
  `keep_intermediate` (default off: every SNAP product is deleted as soon as the next
  step has read it).
- `stamps`: amplitude dispersion threshold, patches (the memory of StaMPS steps 1–4 grows
  with the PS per patch × interferograms), `delete_images_after_prep` (default off: deletes
  `rslc/*.rslc` and `diff0/*.diff` after `mt_prep_snap`, see "How it works"), StaMPS
  parameters by StaMPS name.
- `pystamps`: step range (steps from `start_step` on are recomputed), `native` (Rust) or
  `python` kernels, kernel threads (`cpu_workers`), patches at the same time in step 3
  (`parallel_patches`) and a memory limit (`memory_limit_gb`, default 75 % of the RAM, or of
  the container's memory limit if that is lower;
  a step that needs more stops with an error). `merge_parts` (default 1 = one dataset)
  runs steps 5–8 in that many parts along range when all PS together need too much
  memory (see "How it works", step 4); the whole-Vienna config uses 4, with
  `stamps.parameters.unwrap_gold_n_win: 16` because its one-column parts are too
  narrow for the default unwrapping filter window.
- `export`: `atmosphere_filter` (default on) removes the atmosphere from the time series
  like StaMPS' step 8; its settings are `scn_wavelength` (100 m) and `scn_time_win`
  (365 days) in `stamps.parameters`. Switching it off and running `--steps export`
  (a few seconds) gives the unfiltered series.
- `comparison`: EGMS file and column, grid size, alignment settings.
- `storage`: minimum free disk space before a new SNAP date starts (`min_free_gb`) and the
  largest allowed run folder (`max_run_gb`, default no limit): no step and no SNAP date
  starts while the run folder is larger. On WSL `df` cannot see how much space the Windows
  drive still has, so `max_run_gb` is the safer limit there. If a check fails during the
  `snap` step, the dates that are already running still finish and are kept.

Configs in `config/`:
- `smoke_asc073.yaml`: 5 dates (January 2020), only to check that every step runs.
- `vienna_asc073_2020_2024.yaml`: 208 dates of track 73 (2020–2024), central Vienna, compared with EGMS L2A 073 2020–2024.
- `vienna_asc073_2020_2024_dsm5m.yaml`: the same with the 5 m BEV + Copernicus DSM of `dem_preparation`
  instead of the 30 m Copernicus DEM (own run folder `runs/vienna_asc073_2020_2024_dsm5m`).
- `vienna_asc073_2020_2024_whole.yaml`: the whole of Vienna (bounding box of the city boundary),
  IW1 + IW2, 5 m DSM, 8 × 5 patches, images deleted after `prep`, run folder limited to 85 GB.
- `smoke_asc073_whole.yaml`: the same box with 5 dates (January 2020), to test the two swaths.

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
├── UPSTREAM_ISSUES.md            issue drafts for phidown, sarpyx, pystamps, SNAP and StaMPS
├── CITATION.cff                  how to cite this repository and the software/data it uses
├── environment.yml               conda environment 'snap-stamps'
├── conda-linux-64.lock           exact conda packages of the tested environment (the Docker image uses it)
├── pip-requirements.lock         exact pip packages of that environment (the Docker image uses it)
├── Dockerfile                    container image: SNAP 14, the locked environment, StaMPS tools, this code
├── .dockerignore                 files the image build does not need
├── .github/workflows/
│   └── docker-image.yml          builds and tests the image, pushes it to ghcr.io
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
│   ├── snap_processing.py        step 'snap' (sarpyx / SNAP gpt, split+orbit graph, swath merge)
│   ├── dem_crop.py               the two DEM copies for SNAP (cropped, averaged, EGM96 heights)
│   ├── stamps_parameters.py      StaMPS default parameters -> parms.mat (replaces MATLAB)
│   ├── stamps_prep.py            step 'prep' (mt_prep_snap via sarpyx, optional deletion of the images)
│   ├── pystamps_step.py          step 'stamps' (parms.mat, pystamps steps 1-8)
│   ├── stamps_parts.py           steps 5-8 in parts along range (pystamps.merge_parts) and joining them
│   ├── ps_export.py              step 'export' (GeoParquet points)
│   ├── ps_geolocation.py         height and position of each PS from StaMPS' DEM error
│   ├── atmosphere_filter.py      StaMPS step 8 (atmosphere filter), which pystamps lacks
│   ├── egms_comparison.py        step 'compare' (EGMS)
│   ├── storage.py                free space and run size guards, storage log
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
│   ├── reference/         reference date after split + orbit, one product per swath (kept)
│   ├── dem/               DEM copies for SNAP (~0.04 GB each for the 5 m DSM)
│   └── dates/<date>/      per-date work folder and snap.log (products deleted after export)
├── stamps/                StaMPS dataset: rslc/ diff0/ geo/ dem/ (SNAP export), PATCH_*/, *.mat
├── pystamps_home/         HOME of the pystamps process (its cache, see known issue 10)
└── results/               ps_points.parquet, egms_comparison.json/.png
```

## How it works

```
CDSE burst zips ─► phidown merge ─► SNAP (via sarpyx) ─► StaMPS export ─► mt_prep_snap ─► pystamps 1-8 ─► export ─► EGMS comparison
 (1 burst each)    (one SAFE per    split, orbit, ESD,   rslc/ diff0/      PS candidates    PS selection,    GeoParquet
                    date)           interferogram,       geo/ dem/         (amplitude       unwrapping,
                                    deburst, merge,                        dispersion)      DEM error
                                    subset
```

1. **Bursts → SAFE.** CDSE delivers one zip per burst. SNAP's TOPS operators,
   and ESD in particular, need a normal SLC product with neighbouring bursts
   (ESD measures the azimuth misregistration in the burst overlap). phidown's
   `merge_burst_safes` builds that SAFE for each date, with the bursts of all
   configured swaths.
2. **SNAP (sarpyx).** Single-reference stack, as StaMPS PS needs: every
   secondary date is coregistered to the reference date with back-geocoding
   (orbits + DEM) and ESD, the interferogram is formed with the flat-earth phase
   removed, both products are debursted and cut to the AOI, then
   TopoPhaseRemoval subtracts the topographic phase and adds the DEM height and
   the per-pixel lat/lon, and SNAP's `StampsExport` writes them in StaMPS'
   format. Dates run in parallel.
   **Several swaths** (e.g. the whole of Vienna lies in IW1 and IW2): as in the
   original SNAP2StaMPS and in sarpyx's port of it (`sarpyx.snapflow.snap2stamps`,
   branch `topsar_export_mergeiw_subset_ext_dem`), split, coregistration,
   interferogram and deburst run per swath, then sarpyx's `topsar_merge_products`
   (TOPSAR-Merge) joins the coregistered products and the interferograms before the
   subset and the export. TOPSAR-Merge only joins swaths "from the same Sentinel-1
   product" (it compares the product names). SNAP2StaMPS starts from full SLC
   products, which contain all swaths; here phidown names a SAFE after the time span
   of its bursts, so all swaths of a date go into one assembled SAFE, not one SAFE
   per swath. As for one swath, the subset comes before TopoPhaseRemoval (sarpyx's
   branch does it the other way round), so the 5 m DSM is only needed for the AOI.
   Without `snap.keep_intermediate` every SNAP product is deleted as soon as the
   next step has read it, so a date needs only a few GB of temporary space.
   SNAP reads two copies of the DEM (`dem_crop.py`): for Back-Geocoding the
   footprint of the reference products (the bursts of all swaths plus 0.05°),
   averaged to at most 1″ (~30 m); for TopoPhaseRemoval only the buffered AOI
   (plus 0.05°) at full resolution. Back-Geocoding projects every DEM point, so
   the full 5 m DSM over the whole swath made SNAP run out of memory, while 1″
   is plenty to coregister; the topographic phase, the heights and the lat/lon
   come from the full-resolution copy. SNAP always adds its EGM96 geoid to an
   external DEM (known issue 8), so for an ellipsoidal DEM both copies are
   converted to EGM96 heights first (ellipsoid height − EGM96 undulation, from
   SNAP's own `ww15mgh_b.zip` grid); SNAP's addition then gives back exactly the
   ellipsoid heights.
3. **PS candidates (`mt_prep_snap`).** Pixels with low amplitude dispersion
   (std/mean of the calibrated amplitude over time < 0.4) become candidates;
   their phase, lon/lat and DEM height are extracted.
   After this, the exported images are no longer read: pystamps 0.1.2 reads the
   candidates from `PATCH_*/pscands.1.*` and from `rslc/` and `diff0/` only the
   small `.rslc.par` and `.base` files (checked in its source). With
   `stamps.delete_images_after_prep` the images (`rslc/*.rslc`, `diff0/*.diff`;
   ~60 GB for the whole of Vienna) are deleted once every patch has its candidate
   files. The price: `prep` can only be repeated (e.g. with another `da_threshold`)
   after the `snap` step was repeated (delete `snap/dates`; the reference is reused).
4. **StaMPS steps 1–8 (pystamps).** Phase noise estimation and PS selection
   (steps 2–4), merging of patches (5), 3-D unwrapping with SNAPHU (6),
   estimation of the DEM/look-angle error (7) and the mean velocity (8).
   The StaMPS parameters are StaMPS' own defaults plus the overrides in
   `stamps.parameters`, written to `parms.mat` by `stamps_parameters.py` at the
   start of the `stamps` step (StaMPS would call MATLAB for that).
   **In parts** (`pystamps.merge_parts` > 1, `stamps_parts.py`): steps 5–8 work on
   all PS together, and pystamps' merge needs about 35 kB per PS candidate (known
   issue 13).
   For a large AOI, steps 1–4 still run on the whole StaMPS folder, but steps 5–8
   run once per part: the patch columns are grouped into contiguous parts along
   range with about equal numbers of candidates. Each part is a StaMPS folder of its
   own (`stamps/parts/part_<k>`, links to its patches, own `patch.list` and results;
   the plan is in `stamps/parts/parts.json`). Neighbouring patches overlap by 50
   pixels, and pystamps keeps a PS of the overlap if no other patch of the dataset
   has it, so neighbouring parts share a strip of identical pixels. The export
   aligns every part to the parts before it on these shared PS (median difference:
   one offset per date for the phase, one for the DEM error, one for the velocity),
   keeps every shared pixel once (from the part whose own range contains it) and
   then processes the joined phase like one dataset. The export logs the offsets
   and the remaining difference per part.
   *Width:* step 6 resamples a part on a grid of `unwrap_grid_size` (200 m) cells
   and filters it with a window of `unwrap_gold_n_win` cells (StaMPS default 32);
   pystamps, like StaMPS, stops if the part has fewer cells across. Before any step
   runs, the `stamps` step estimates every part's grid from the candidates' lon/lat
   (turned to the satellite track, as pystamps does) and stops with a message if a
   part is too narrow, so a run cannot stop after half of the parts. One range column
   of the whole-Vienna run is ~4.9 km (24 cells), hence `unwrap_gold_n_win: 16` there.
   *Tested* on 10 patches of the whole-Vienna run (2026-12-17): 2 parts against one
   dataset gave the same 55,017 PS; velocities differed by 0.06 mm/yr RMS, the time
   series by 0.16 mm per PS (median; 95 % below 1.9 mm). The window of 16 instead of
   32 changed the one-dataset velocities by 0.06 mm/yr RMS.
5. **Export.** StaMPS' "v-dso" product: unwrapped phase minus DEM-error phase,
   minus the atmosphere of StaMPS' step 8 (`atmosphere_filter.py`; pystamps does
   not run it, known issue 5), minus a plane per interferogram, referenced to the
   mean of all PS, in mm (positive = towards the satellite, as in EGMS).
   Every PS also gets its **height** and **position**: SNAP places a pixel at the
   DEM height; StaMPS estimates how far the scatterer is above or below the DEM
   (look-angle error `K_ps_uw`), and `ps_geolocation.py` converts it to metres
   (`dem_error_m`) and moves the point along the line of sight by
   `dem_error_m / tan(incidence)`. Columns: `lon`, `lat`, `height_m` (estimated
   scatterer), `lon_dem`, `lat_dem`, `height_dem_m` (pixel centre on the DEM),
   `dem_error_m`, `coherence`, `velocity_mm_yr`, `velocity_fit_mm_yr`,
   `atmosphere_rms_mm` (RMS of the removed atmosphere) and one column per date.
   Not included (see `InSAR_pipeline_new` for those): sub-pixel position, timing,
   tropospheric and tidal corrections of the position.
6. **EGMS comparison.** Same method as the ADUCAT validation: 40 m cells in
   EPSG:31256, alignment on commonly stable cells, RMSE/NMAD/correlation.

## Known issues of the ESA tools

Found while building this pipeline; each is worked around here and should be reported upstream.
Ready-to-paste issue texts, and the repository each one belongs to, are in
[UPSTREAM_ISSUES.md](UPSTREAM_ISSUES.md).

1. **phidown 0.1.33 – old bursts cannot be merged.** `merge_burst_safes` needs the
   `<burstId>` element in each burst's annotation. Products processed with the
   Sentinel-1 IPF before 3.40 (in the Vienna data: 2020 and most of 2021) do not
   have it, and phidown stops with "Missing burstId in burst metadata".
   *Workaround:* `safe_assembly.py` extracts the zips to a temporary folder and
   adds the burst ID from the CDSE file name.
   Reported: [phidown #43](https://github.com/ESA-PhiLab/phidown/issues/43).
2. **sarpyx 1.0.1 – SNAP2StaMPS recipe keeps the topographic phase.**
   `pipelines/double_product/snap2stamps.py` forms the interferogram without
   `subtract_topographic_phase` and has no TopoPhaseRemoval step, so the
   exported "differential" interferograms would still contain the topography.
   *Workaround:* the steps are written out in `snap_processing.py`, with SNAP's
   TopoPhaseRemoval after deburst and subset (the order of the original
   SNAP2StaMPS scripts, so it only needs the DEM of the AOI).
   Reported: [sarpyx #46](https://github.com/ESA-PhiLab/sarpyx/issues/46).
3. **sarpyx 1.0.1 – lat/lon bands for StaMPS (to be verified).** The recipe adds
   `orthorectifiedLat/Lon` with a BandMaths step from the product's `latitude`/`longitude`
   tie-point grids, i.e. interpolated from the coarse annotation geolocation grid
   instead of computed per pixel with the DEM. *Approach here:* TopoPhaseRemoval's
   own per-pixel lat/lon bands (`outputLatLonBands`, computed with the DEM) are used.
   Asked: [sarpyx #47](https://github.com/ESA-PhiLab/sarpyx/issues/47).
4. **pystamps 0.1.2 – defaults differ from StaMPS** when `parms.mat` is missing
   (e.g. PERCENT instead of DENSITY selection, `weed_neighbours` 'y' instead of 'n').
   *Workaround:* `parms.mat` with StaMPS' defaults is always written.
5. **pystamps 0.1.2 – step 8 is not StaMPS' step 8.** StaMPS' step 8 estimates
   spatially correlated noise (`scn2.mat`: mostly the atmosphere of each date);
   pystamps' step 8 computes the mean velocity (`mean_v.mat`) and an unwrapping
   noise model. *Workaround:* `atmosphere_filter.py` ports `ps_scn_filt.m` to
   Python (same parameters; Gaussian in space computed on a grid; `scn_deramp_ifg`
   and kriging not supported) and the export applies it (`export.atmosphere_filter`).
   pystamps' `velocity_mm_yr` is computed without it; `velocity_fit_mm_yr` with it.
6. **StaMPS `mt_prep_snap` calls MATLAB** once (default parameters); without
   MATLAB this prints "matlab: Command not found" and continues. Harmless here,
   because `parms.mat` is written in Python.
7. **sarpyx 1.0.1 + SNAP 14 – TOPSAR-Split rejects burst SAFEs.** A SAFE merged
   from the CDSE bursts of one swath contains only that swath. SNAP's TOPSAR-Split refuses it
   ("Source product should be multi sub-swath SLC burst product") unless SNAP 14's
   new option `enableSingleSwathMode` is set, and sarpyx's `topsar_split` has no
   such argument (it was written for SNAP 13). *Workaround:* `snap_processing.py`
   runs Read → TOPSAR-Split (single-swath mode) → Apply-Orbit-File → Write as one
   small graph through sarpyx's public `run_graph`. This also saves writing the
   split product to disk. Reported: [sarpyx #48](https://github.com/ESA-PhiLab/sarpyx/issues/48).
8. **SNAP 14 – Back-Geocoding and TopoPhaseRemoval always add the EGM96 geoid to
   an external DEM.** Unlike Interferogram and Terrain-Correction, these two
   operators have no `externalDEMApplyEGM` parameter (`gpt <operator> -h`), and the
   DEM reader adds EGM96 by default (measured in the smoke test: exported height −
   DSM = +44.85 m, the EGM96 undulation at Vienna). Correct for geoid DEMs (EGM2008
   Copernicus tiles: SNAP only knows EGM96, a few decimetres apart around Vienna),
   ~45 m wrong for ellipsoidal DEMs (`cop_dem.tif`, the dem_preparation DSMs).
   *Workaround:* for `dem_vertical_datum: ellipsoid`, `dem_crop.py` converts both
   DEM copies to EGM96 heights with SNAP's own grid (`ww15mgh_b.zip`, downloaded
   into the run's `snap_userdir` if missing), so SNAP's addition gives back the
   ellipsoid heights (smoke test after the fix: −0.07 m). The input DEM is not changed.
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
    Equal patches do not mean equal PS counts: in the whole-Vienna run the 40 patches
    hold 1.3–148 thousand candidates (dense city centre), and step 3 of the largest
    patch did not fit in its share of 4.3 GB (4 patches at once). `--resume` then
    computes only that patch, with the whole limit. With all 16 kernel threads, step
    4 of a 75k-PS patch went over 17.4 GB; on synthetic data the kernel needs about
    7.8 + 1.6 × threads arrays of edges × interferograms × 8 bytes, so
    `pystamps.cpu_workers: 4` lets even the 148k-PS patch fit (4.7 min).
13. **pystamps 0.1.2 – the merge of step 5 keeps about three copies of all patch
    data.** `stage5_merge_and_ifgstd` holds all loaded patches, the selected rows of
    every patch and the joined arrays at the same time (plus complex128 temporaries).
    Measured on 10 patches of the whole-Vienna run with 208 dates: 2.7 GB for 69
    thousand candidates, about 35 kB per candidate, more than steps 6–8 need (at most
    1.5 GB). For the 1.05 million candidates of the whole of Vienna (8.1 GB of
    per-patch files) that is far more than the 17.4 GB limit, where the merge stopped. *Workaround:* `pystamps.merge_parts` runs steps 5–8 in parts along range
    and the export joins them (see "How it works", step 4).
14. **pystamps 0.1.2 – a failing merged step is reported as "not yet fully
    ported".** Every error of steps 5–8 on the merged dataset, also a check of the
    input such as "Minimum resampled grid dimension (23) is smaller than prefilter
    window (32)" in step 6, is reported as "merged execution is not yet fully
    ported", and steps 7 and 8 then fail with the same message. The real cause is the
    text after "Expected output: …". *Workaround:* the check of the part widths
    (see "How it works", step 4) stops before pystamps runs.

Not a tool issue, but good to know: Python 3.14 starts worker processes with
"forkserver" by default, which needs a Unix socket; some sandboxes forbid that.
The SNAP step therefore uses the "spawn" start method. pystamps uses the default
and stops with "PermissionError: Operation not permitted" in such a sandbox (not in
a normal terminal). For tests there, a `sitecustomize.py` on `PYTHONPATH` that calls
`multiprocessing.set_start_method("spawn", force=True)` makes it work.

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

**This run used a wrong DEM datum** (`egm2008` for `cop_dem.tif`, which already holds
ellipsoid heights; fixed in the config on 2026-12-10). SNAP added the geoid a second
time, so `height_dem_m` is 44.7 m too high (median, against the DEM) and every point is
66 m too far east-north-east: against EGMS the best match is a shift of 65 m west and
10 m south, exactly 44.7 m / tan(34°) along the look direction (79.8°). The velocities
hardly change (a uniform height error cancels in the referencing), but the cell-wise
EGMS comparison below used shifted points. The positions need a new `snap` run.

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
`results/egms_comparison.png`). TODO: check this again after a run with the correct
datum: the 66 m shift moves points into neighbouring cells, which blurs small
subsidence areas.

The new export (height, position, atmosphere filter) on this run's pystamps results:
heights above the DEM ±19 m (1st–99th percentile, IQR ±5 m); the atmosphere filter
removes a median of 1.6 mm RMS per point and lowers the scatter of the time series
around a straight line from 3.0 to 2.4 mm; the velocities change by 0.06 mm/yr
(median). Export with the filter: 8 s, 2.5 GB RAM.

Time per SNAP pair (2 pairs in parallel): SAFE assembly 4 s, split + orbit 5 s,
Back-Geocoding + ESD 82 s, interferogram 43 s, deburst + subset 16 s, StampsExport 7 s.
Run folder: 2.5 GB after `prep`, 8.1 GB after all steps (`stamps/` 7.0 GB,
`pystamps_home/` cache 0.5 GB, `snap/` 0.5 GB, `results/` 0.2 GB); the temporary SNAP
products of a running pair (about 4.3 GB) are deleted after each date.

### Whole Vienna (`config/vienna_asc073_2020_2024_whole.yaml`)

The bounding box of the city (~30 × 23 km) lies in IW1 (west, ~76 %) and IW2 (east)
of track 73, so both swaths are processed and merged (4 bursts: 154935/154936 in
each swath). The merged AOI image has 8904 × 2070 pixels, 33 × the central test area.

**Smoke test** (`config/smoke_asc073_whole.yaml`, 5 dates of January 2020, 2026-12-14):
all steps ran, with no gap in the PS density along the IW1/IW2 seam.

| | Measured |
| --- | --- |
| SNAP | 407 s per date with 2 dates in parallel (≈ 3.4 min per date); peak RAM 18.2 of 23 GB; ~3.2 GB of temporary products per running date |
| Export | 147 MB per image (`.rslc` and `.diff` each) |
| `prep` | 47 s, 40 patches; deleting the images freed 1.2 GB |
| pystamps | 36 min, peak RAM 6.8 GB, for 12.7 million candidates: with 5 amplitudes the amplitude dispersion means little, so 70 % of all pixels pass. Not representative of the full run. |
| Run folder | peak 8.6 GB (during SNAP), 9.1 GB at the end |

**Expected for 2020–2024 (208 dates)**, from the smoke test and the central 5 m DSM run:

| | Time | Run folder |
| --- | --- | --- |
| `snap` | ~12 h (207 dates × 407 s / 2) | grows to ~65 GB (exported images ~57 GB, temporary products of 2 dates, reference, DEM) |
| `prep` | ~15–30 min (reads all images) | images deleted afterwards: ~6 GB |
| `stamps` | ~4–8 h (~1.3 million PS expected, 9 × the central area: EGMS has 9 × as many points in the box) | ~50 GB (pystamps files grow with the PS) |
| `export`, `compare` | minutes | ~50 GB |
| **Total** | **~17–21 h** | **peak ~65 GB**, limited by `storage.max_run_gb: 85` |

**First full run** (started 2026-12-14 11:36):

| | Measured |
| --- | --- |
| `snap` | 11 h 37 min for 207 dates (3.4 min per date, 2 in parallel); run folder 57.6 GB afterwards |
| `prep` | 13 min, 40 patches, 1.05 million candidates; deleting the images freed 56.3 GB (run folder 3.1 GB) |
| pystamps steps 1–2 | 1 h 27 min |
| pystamps step 3 | stopped after 2 h 06 min: 39 of 40 patches done (99.6 % of their candidates kept); PATCH_18 (148,095 candidates, city centre) needed more than its 4.3 GB share. Continued with `--resume`: PATCH_18 alone took 79 min (147,900 PS kept) |
| pystamps step 4 | stopped after 4 min: PATCH_1–11 done, PATCH_12 (75,240 PS) needed more than 17.4 GB with all 16 kernel threads. Continued with `--resume` and `pystamps.cpu_workers: 4`: 28 min for all patches, PATCH_18 4.7 min; 1.04 million PS kept (with the patch overlaps) |
| pystamps step 5 | the merge of all patches stopped at the 17.4 GB limit (known issue 13). Continued with `--resume`, `pystamps.merge_parts: 4` (parts of at most 325 thousand candidates, ~12 GB expected) and `stamps.parameters.unwrap_gold_n_win: 16` (two parts are one column wide, 24 cells of 200 m; see "How it works", step 4) |
| pystamps steps 5–8 in 4 parts | 4.5 min in total (47–84 s per part); 256,239 + 252,432 + 163,061 + 162,726 PS; machine peak ~13 of 23 GB |
| `export` | 2 min 15 s, peak ~10 GB; the parts were aligned on 12,928–19,182 shared PS each (velocity offsets −0.14 to +0.01 mm/yr, remaining difference 0.8–1.9 mm per PS) and joined to **784,378 PS**; velocity median 0.00 mm/yr (IQR −0.34 … 0.32); height above the DEM median 0.5 m (1–99 %: −16 … 19 m), position shift median 6 m; the atmosphere filter removed a median of 3.1 mm per point |
| `compare` | 3 s; see the table below |

Run folder after all steps: 30.8 GB (`stamps/` with the part results).

EGMS comparison (EGMS L2A 073 2020–2024, 40 m cells inside the AOI, after removing the
offset between the two reference points):

| Cells used | N | RMSE | NMAD | r | within ±2 mm/yr |
| --- | --- | --- | --- | --- | --- |
| all common cells | 123 494 | 0.54 mm/yr | 0.34 mm/yr | 0.58 | 99 % |
| ≥ 2 points of each dataset | 100 753 | 0.46 mm/yr | 0.31 mm/yr | 0.65 | 99.5 % |
| ≥ 5 points of each dataset | 56 466 | 0.36 mm/yr | 0.26 mm/yr | 0.75 | 99.7 % |
| ≥ 10 points of each dataset | 19 917 | 0.30 mm/yr | 0.23 mm/yr | 0.81 | 99.8 % |

The RMSE is lower than in the central area (0.54 against 0.78 mm/yr), but r is lower
too: most of the city is stable, so the velocities vary little, and r depends on that
spread. Inside the AOI we have 693,439 PS, EGMS has 1,446,002.
No steps at the part boundaries: ours − EGMS, in 500 m strips across the satellite track,
changes by at most 0.02 mm/yr from the last strip of one part to the first strip of the
next (e.g. −0.180 / −0.165 mm/yr at the part_2 | part_3 boundary). Across the whole city
ours − EGMS changes smoothly by a few tenths of a mm/yr, inside the parts as well: a
large-scale difference to EGMS, not an effect of the parts.

Without deleting the images the run folder would need ~105 GB, more than this
machine has. The memory of pystamps' steps 5–8 grows with the PS of all patches
together; the memory limit (`pystamps.memory_limit_gb`) stops a step that needs too
much with an error instead of crashing WSL.

<!-- BEGIN license-citation: generated from ../licence_report/report_data.py, edit there and rerun write_citation_files.py -->
## License, citation and third-party software

**License:** not chosen yet. Until a `LICENSE` file is added, all rights are reserved: the code may be read, but not reused.
No dependency forces a particular licence on this code.

**How to cite this repository:** see [`CITATION.cff`](CITATION.cff) (on GitHub: "Cite this repository").

### Software and data to cite

When you publish results made with this code, please also cite:

- **ESA SNAP (software).** European Space Agency. SNAP - ESA Sentinel Application Platform, version 14.0 (software, GPL-3.0). https://step.esa.int
- **SNAP-StaMPS processing - Foumelis et al. (2018).** Foumelis, M., Delgado Blasco, J. M., Desnos, Y.-L., Engdahl, M., Fernandez, D., Veci, L., Lu, J., & Wong, C. (2018). ESA SNAP - StaMPS integrated processing for Sentinel-1 persistent scatterer interferometry. IGARSS 2018, 1364-1367. https://doi.org/10.1109/IGARSS.2018.8519545
- **sarpyx (software).** Del Prete, R., Daga, G., Fieldhouse, S., Amieva, J., Leonard, C., Marsocci, V., & Gmelich Mejling, E. sarpyx, version 1.0.1 (software, Apache-2.0). ESA Φ-lab. https://github.com/ESA-PhiLab/sarpyx
- **phidown - Del Prete (2025).** Del Prete, R. (2025). phidown: A Python Tool for Streamlined Data Downloading from CDSE. Zenodo. https://doi.org/10.5281/zenodo.15332053
- **StaMPS - Hooper et al. (2004, 2007).** Hooper, A., Zebker, H., Segall, P., & Kampes, B. (2004). A new method for measuring deformation on volcanoes and other natural terrains using InSAR persistent scatterers. Geophysical Research Letters, 31(23), L23611. https://doi.org/10.1029/2004GL021737 -- Hooper, A., Segall, P., & Zebker, H. (2007). Persistent scatterer interferometric synthetic aperture radar for crustal deformation analysis, with application to Volcán Alcedo, Galápagos. Journal of Geophysical Research: Solid Earth, 112(B7), B07407. https://doi.org/10.1029/2006JB004763 -- Software: StaMPS, https://github.com/dbekaert/StaMPS (GPL-3.0).
- **pystamps (software).** pySTAMPS contributors. pystamps (PyPI: pystamps-insar), version 0.1.2: StaMPS-style InSAR processing in Python and Rust (software, Apache-2.0). ESA Φ-lab. https://github.com/ESA-PhiLab/pystamps
- **SNAPHU - Chen & Zebker (2000, 2001, 2002).** Chen, C. W., & Zebker, H. A. (2000). Network approaches to two-dimensional phase unwrapping: intractability and two new algorithms. Journal of the Optical Society of America A, 17(3), 401-414. https://doi.org/10.1364/JOSAA.17.000401 -- Chen, C. W., & Zebker, H. A. (2001). Two-dimensional phase unwrapping with use of statistical models for cost functions in nonlinear optimization. JOSA A, 18(2), 338-351. https://doi.org/10.1364/JOSAA.18.000338 -- Chen, C. W., & Zebker, H. A. (2002). Phase unwrapping for large SAR interferograms: statistical segmentation and generalized network models. IEEE Transactions on Geoscience and Remote Sensing, 40(8), 1709-1719. https://doi.org/10.1109/TGRS.2002.802453
- **Triangle - Shewchuk (1996).** Shewchuk, J. R. (1996). Triangle: Engineering a 2D quality mesh generator and Delaunay triangulator. In M. C. Lin & D. Manocha (Eds.), Applied Computational Geometry: Towards Geometric Engineering, Lecture Notes in Computer Science 1148, 203-222. Springer. https://doi.org/10.1007/BFb0014497
- **GDAL - GDAL/OGR contributors.** GDAL/OGR contributors (2026). GDAL/OGR Geospatial Data Abstraction software Library. Open Source Geospatial Foundation. https://doi.org/10.5281/zenodo.5884351
- **PROJ / pyproj.** PROJ contributors (2026). PROJ coordinate transformation software library. Open Source Geospatial Foundation. https://doi.org/10.5281/zenodo.5884394 (used through pyproj: Snow, A. D., et al. pyproj4/pyproj. Zenodo. https://doi.org/10.5281/zenodo.2592232)
- **NumPy - Harris et al. (2020).** Harris, C. R., Millman, K. J., van der Walt, S. J., et al. (2020). Array programming with NumPy. Nature, 585, 357-362. https://doi.org/10.1038/s41586-020-2649-2
- **SciPy - Virtanen et al. (2020).** Virtanen, P., Gommers, R., Oliphant, T. E., et al. (2020). SciPy 1.0: Fundamental algorithms for scientific computing in Python. Nature Methods, 17, 261-272. https://doi.org/10.1038/s41592-019-0686-2
- **pandas - McKinney (2010).** McKinney, W. (2010). Data structures for statistical computing in Python. Proceedings of the 9th Python in Science Conference, 56-61. https://doi.org/10.25080/Majora-92bf1922-00a -- and The pandas development team. pandas-dev/pandas: Pandas. Zenodo. https://doi.org/10.5281/zenodo.3509134
- **h5py - Collette (2013).** Collette, A. (2013). Python and HDF5. O'Reilly Media. Software: https://www.h5py.org (BSD-3-Clause).
- **GeoPandas (Zenodo).** Jordahl, K., Van den Bossche, J., et al. geopandas/geopandas (software, BSD-3-Clause). Zenodo. https://doi.org/10.5281/zenodo.3946761
- **Apache Arrow / pyarrow.** Apache Software Foundation. Apache Arrow and its Python bindings pyarrow (software, Apache-2.0). https://arrow.apache.org
- **Matplotlib - Hunter (2007).** Hunter, J. D. (2007). Matplotlib: A 2D graphics environment. Computing in Science & Engineering, 9(3), 90-95. https://doi.org/10.1109/MCSE.2007.55
- **Copernicus Sentinel-1 data.** Copernicus Sentinel-1 data (SLC products, bursts and precise orbit files), European Union / European Space Agency, obtained from the Copernicus Data Space Ecosystem (https://dataspace.copernicus.eu). Required credit for products derived from it: 'Contains modified Copernicus Sentinel data [year(s)]'.
- **Copernicus DEM GLO-30.** European Space Agency & Airbus (2022). Copernicus DEM GLO-30. https://doi.org/10.5270/ESA-c5d3d65. Required notice: '© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved'.
- **BEV ALS DSM/DTM.** BEV - Bundesamt für Eich- und Vermessungswesen. ALS DSM and ALS DTM, 1 m height grids (Höhenraster), https://data.bev.gv.at, licence CC BY 4.0 according to the BEV product metadata. Credit e.g. 'Datenquelle: BEV' / '© BEV'; check the exact wording in the metadata of the edition you use.
- **EGMS - CLMS; Crosetto et al. (2021).** European Ground Motion Service (EGMS), Copernicus Land Monitoring Service, https://egms.land.copernicus.eu. Credit: 'Generated using European Union's Copernicus Land Monitoring Service information' (+ product/release and access date); mark modified data as modified. Service description: Crosetto, M., Solari, L., Balasis-Levinsen, J., Bateson, L., Casagli, N., Frei, M., Oyen, A., Moldestad, D. A., & Mróz, M. (2021). Deformation monitoring at European scale: the Copernicus Ground Motion Service. ISPRS Archives, XLIII-B3-2021, 141-146. https://doi.org/10.5194/isprs-archives-XLIII-B3-2021-141-2021

### Third-party software and licences

| Package | Version | Licence | Used for |
| --- | --- | --- | --- |
| phidown | 0.1.33 | Apache-2.0 | imported: burst search and download, bursts -> SAFE |
| sarpyx | 1.0.1 | Apache-2.0 | imported: runs SNAP's gpt (SNAP2StaMPS recipe) and mt_prep_snap |
| pystamps (pystamps-insar) | 0.1.2 | Apache-2.0 | StaMPS steps 1-8, run as a separate program; its .mat reader and file lists are imported |
| ESA SNAP (installed separately) | 14.0 | GPL-3.0 | SAR processing, run as a separate program (gpt) |
| StaMPS mt_prep_snap + C++ tools | 4.1-beta (c159eb8) | GPL-3.0 | PS candidates; downloaded, patched and built by scripts/install_stamps_tools.sh, run as separate programs |
| SNAPHU (conda package snaphu) | 0.4.1 | (Apache-2.0 OR BSD-3-Clause) AND SNAPHU licence | run by pystamps in step 6 (unwrapping); the CS2 part is non-commercial only |
| Triangle | 1.6 | Triangle terms: not to be sold or included in commercial products without a licence (conda-forge: 'MIT-like') | Delaunay networks in pystamps steps 4 and 7 (optional; scipy otherwise, per environment.yml) |
| tcsh / gawk | 6.24 / 5.4 | BSD-3-Clause / GPL-3.0-or-later | run the StaMPS csh scripts |
| GDAL / pyproj / Shapely / GeoPandas | 3.13 / 3.8 / 2.2 / 1.2 | MIT / MIT / BSD-3 / BSD-3 | DEM copies, coordinates, AOI, EGMS comparison |
| NumPy / SciPy / pandas / h5py | 2.5 / 1.18 / 3.1 / 3.16 | BSD-3-Clause | numerics, .mat files |
| pyarrow / Matplotlib | 26 / 3.11 | Apache-2.0 / PSF-based | GeoParquet export, quick-looks |
| tifffile / s5cmd / PyYAML / pytest | - | BSD-3 / MIT / MIT / MIT | phidown helpers, config, tests |

Installed indirectly:

- mat73 (GPL-3.0) through pystamps: pystamps' read_mat, which snap_stamps/ps_export.py imports, reads MATLAB v7.3 files with mat73, so the export step runs GPL code in the same program.
- make and the C++ compiler (GPL-3.0; GCC with the runtime library exception) only build the StaMPS tools; the exception means the built programs are not affected by the compiler's licence.
- librttopo (GPL-2.0-or-later) through GDAL/SpatiaLite and readline (GPL-3.0) through Python, as in all conda environments.

### Data and required credits

- Copernicus Sentinel-1 data: credit 'Contains modified Copernicus Sentinel data [year]'
- Copernicus DEM GLO-30: Copernicus DEM notice (© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved) + DOI 10.5270/ESA-c5d3d65
- BEV ALS DSM/DTM: CC BY 4.0: credit BEV and note your changes
- EGMS - CLMS; Crosetto et al. (2021): 'Generated using European Union's Copernicus Land Monitoring Service information'; mark modified data

### Notes for redistribution

- ESA SNAP (GPL-3.0) is installed separately and the StaMPS tools (GPL-3.0) are downloaded and built by scripts/install_stamps_tools.sh; neither is part of this repository. Whoever ships them, e.g. in a Docker image, must include their licence texts and source code, including the patch the install script applies.
- pystamps runs SNAPHU (step 6) and Triangle (steps 4 and 7). SNAPHU's CS2 solver part is licensed for non-commercial use only, and SNAPHU may not be passed on for a fee. Triangle may not be sold or included in commercial products without a licence from its author (the conda-forge package declares 'MIT-like').
- pystamps reads its MATLAB v7.3 files with mat73 (GPL-3.0), which the export step loads through pystamps.io.mat.
<!-- END license-citation -->
