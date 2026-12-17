# Upstream issues: drafts to post

This file has the problems found in the ESA tools and in StaMPS while building this
pipeline, written as issue texts that can be pasted straight into GitHub. The
background for each one is in [README.md → Known issues of the ESA tools](README.md#known-issues-of-the-esa-tools)
(the numbers K1–K12 below refer to that list).

Checked on 2026-12-10:
- each problem is still in the code on `main` of the upstream repository (not only in the pinned release);
- none of them has been reported yet (open and closed issues searched). M2 was added later the
  same day: GitHub issues of microwave-toolbox and s1tbx searched for "TopoPhaseRemoval" and
  "EGM", nothing found; the STEP forum was not searched (do that before posting M2).
- S4 was withdrawn on the same day: SNAP 14's Back-Geocoding itself has no
  `externalDEMApplyEGM`, so sarpyx cannot pass it (now part of M2; see "Not worth posting").

Posted so far (2026-12-10): P1, S1, S2, S3; links in the table. S1 and S2 were posted with
the first version of our workaround, so each has an optional follow-up comment below.

## Overview: what goes where

| ID | Post to | Type | Title (short) | Priority | README | Posted |
| --- | --- | --- | --- | --- | --- | --- |
| P1 | [ESA-PhiLab/phidown → Issues](https://github.com/ESA-PhiLab/phidown/issues/new) | bug | burst merge fails for IPF < 3.40 (no `<burstId>`) | high | K1 | [#43](https://github.com/ESA-PhiLab/phidown/issues/43) |
| S1 | [ESA-PhiLab/sarpyx → Issues](https://github.com/ESA-PhiLab/sarpyx/issues/new) | bug | snap2stamps recipe keeps the topographic phase | high | K2 | [#46](https://github.com/ESA-PhiLab/sarpyx/issues/46) (follow-up comment open) |
| S2 | [ESA-PhiLab/sarpyx → Issues](https://github.com/ESA-PhiLab/sarpyx/issues/new) | question / bug | snap2stamps lat/lon from tie-point grids | medium | K3 | [#47](https://github.com/ESA-PhiLab/sarpyx/issues/47) (follow-up comment open) |
| S3 | [ESA-PhiLab/sarpyx → Issues](https://github.com/ESA-PhiLab/sarpyx/issues/new) | feature (blocks phidown → sarpyx) | `topsar_split` lacks `enableSingleSwathMode` | high | K7 | [#48](https://github.com/ESA-PhiLab/sarpyx/issues/48) |
| Y1 | [ESA-PhiLab/pystamps → Issues](https://github.com/ESA-PhiLab/pystamps/issues/new) | bug | fallback parameters differ from StaMPS | high | K4 (+K6) | – |
| Y2 | [ESA-PhiLab/pystamps → Issues](https://github.com/ESA-PhiLab/pystamps/issues/new) | bug / docs | step 8 does not filter the atmosphere (no `scn2.mat`) | high | K5 | – |
| Y3 | [ESA-PhiLab/pystamps → Issues](https://github.com/ESA-PhiLab/pystamps/issues/new) | feature | cache folder fixed to `~/.cache/pystamps` | low | K10 | – |
| Y4 | [ESA-PhiLab/pystamps → Issues](https://github.com/ESA-PhiLab/pystamps/issues/new) | performance | step 4 memory, all patches at once | medium | K12 | – |
| Y5 | [ESA-PhiLab/pystamps → Issues](https://github.com/ESA-PhiLab/pystamps/issues/new) | performance | step 5 merge keeps ~3 copies of all patch data | medium | K13 | – |
| Y6 | [ESA-PhiLab/pystamps → Issues](https://github.com/ESA-PhiLab/pystamps/issues/new) | usability | merged step errors reported as "not yet fully ported" | low | K14 | – |
| M1 | [senbox-org/microwave-toolbox → Issues](https://github.com/senbox-org/microwave-toolbox/issues/new) (SNAP) | bug | StampsExport `.par`: rounded spacings, near = centre = far range | medium | K11 | – |
| M2 | [senbox-org/microwave-toolbox → Issues](https://github.com/senbox-org/microwave-toolbox/issues/new) (SNAP) | bug | Back-Geocoding and TopoPhaseRemoval always add EGM96 to an external DEM | high | K8 | – |
| T1 | [dbekaert/StaMPS → Issues](https://github.com/dbekaert/StaMPS/issues/new) **+ pull request** | bug | byte swap removed by modern GCC (`int` functions without `return`) | high | K9 | – |
| C1 | [CDSE forum](https://forum.dataspace.copernicus.eu) (or the CDSE help desk) | bug | burst catalogue `Name` always starts with `S1A` | medium | – | – |

Not worth posting (reasons at the end): K6 (`mt_prep_snap` calls MATLAB), the
Python 3.14 "forkserver" note and the withdrawn S4. C1 goes to CDSE, not GitHub.

### Issues or Discussions?

All of these are bugs or concrete feature requests, so they belong in **Issues**.
Only phidown has Discussions enabled; sarpyx, pystamps, StaMPS and microwave-toolbox
have Issues only.

### Tips for posting

- Post one issue per problem (the IDs above), so each can be closed on its own.
- Post M2 before the follow-up comment on S1: the comment refers to M2, so put M2's link
  into it first.
- Order: phidown and sarpyx first (they are the most active: commits in December 2026),
  then pystamps, microwave-toolbox and StaMPS.
- SNAP (microwave-toolbox): GitHub Issues are used there (e.g. #154 was fixed by PR #155
  within days). The other official channel is the STEP forum (https://forum.step.esa.int).
- StaMPS has had no commit since February 2023 (52 open issues). An issue there will
  probably not be answered, so open a **pull request** with the fix as well: even if it is
  never merged, other users find it. How to do that is under T1.
- After posting, put the link into the overview table above and into the matching item of
  the README's known issues, so the workaround can be removed once upstream is fixed.
- Logs and examples below contain no local paths or names. Keep it that way when adding more.

---

## phidown — https://github.com/ESA-PhiLab/phidown/issues/new

### P1 · Title: `merge_burst_safes fails for bursts processed with IPF < 3.40: "Missing burstId in burst metadata"`

````markdown
**Environment**
- phidown 0.1.33 (PyPI), Python 3.14, Linux
- The code in question is unchanged on `main` (2026-12-10).

**What happens**

`phidown.s1_burst_merge.merge_burst_safes` stops with

```
BurstMergeError: Missing burstId in burst metadata
```

for CDSE burst products whose source SLC was processed with a Sentinel-1 IPF older
than 3.40. In our stack (track 73 ascending, IW1, bursts 154935/154936, 2020–2024)
this affects all of 2020 and most of 2021, e.g.
`S1A_SLC_20200106T164220_154935_IW1_VV_152540.zip` (manifest: `Sentinel-1 IPF`
version `003.10`).

**Cause**

`_record_from_paths` (and `_record_from_raw_tree`) read the burst ID only from the
`<burstId>` element of the burst in the annotation XML:

```python
burst_id = _parse_int(_first_text(burst, "burstId"), "burstId")
```

This element exists only since IPF 3.40, when the ESA burst ID was introduced. The
annotations of older products have `<burst>` without `<burstId>`, but CDSE still
serves them as burst products, and the ESA burst ID is part of their file name
(`..._154935_IW1_...`).

**Expected**

Bursts from before IPF 3.40 can be merged too.

**Suggestion**

If `<burstId>` is missing, fall back to
1. the burst ID in the name of the CDSE burst product (`_parse_safe_name` already
   reads fallback identifiers from the SAFE name), or
2. the burst ID computed from the burst's azimuth time relative to the ascending node
   crossing (the definition of the ESA burst ID),

and log a warning that the fallback was used.

**Workaround we use**

Extract each burst zip to a temporary folder and insert
`<burstId>{ID from the file name}</burstId>` right after `<burst>` in the annotation
XMLs before calling `merge_burst_safes`. With that, the merged SAFEs of 2020 work in
SNAP (split, back-geocoding + ESD, interferogram) like the newer ones.
````

---

## sarpyx — https://github.com/ESA-PhiLab/sarpyx/issues/new

Context sentence that fits at the top of the sarpyx issues (optional):
*"We use sarpyx to drive SNAP 14 for a SNAP → StaMPS PS-InSAR stack (Sentinel-1,
208 dates, bursts merged with phidown)."*

### S1 · Title: `snap2stamps recipe: interferogram keeps the topographic phase (subtract_topographic_phase not set)`

````markdown
**Environment**
- sarpyx 1.0.1 (PyPI), ESA SNAP 14.0.0
- The code in question is unchanged on `main` (2026-12-10).

**What happens**

`sarpyx/pipelines/double_product/snap2stamps.py` builds the Interferogram step with

```python
"subtract_flat_earth_phase": True,
"dem_name": dem_name,
"output_elevation": True,
"output_lat_lon": True,
```

but without `subtract_topographic_phase`, whose default in `GPT.interferogram()` is
`False`. The recipe has no `TopoPhaseRemoval` step either. So the interferograms that
`StampsExport` writes to `diff0/` still contain the topographic phase. No error or
warning is raised.

**Why it matters**

StaMPS expects differential interferograms in `diff0/` (flat earth *and* topography
removed), as the SNAP2StaMPS graphs produce them. StaMPS only models a residual DEM
error (`max_topo_err`, 20 m by default), so the full topographic phase ruins PS
selection and unwrapping in hilly areas.

**Expected**

`"subtract_topographic_phase": True` in the recipe's Interferogram step (or a
TopoPhaseRemoval step after it).

**Related**

`steps()` has a `dem_name` parameter but no way to pass an external DEM file (or its
no-data value / EGM option) to Back-Geocoding and Interferogram, so the recipe can only
use the DEMs SNAP downloads itself.

**Workaround we use**

We call the operators ourselves instead of using the recipe:

```python
gpt.interferogram(
    subtract_flat_earth_phase=True,
    subtract_topographic_phase=True,
    include_coherence=False,
    dem_name="External DEM",
    external_dem_file=dem_file,
    external_dem_no_data_value=no_data,
    external_dem_apply_egm=apply_egm,
    output_elevation=True,
    output_lat_lon=True,
)
```
````

**Posted** as [sarpyx #46](https://github.com/ESA-PhiLab/sarpyx/issues/46) with the text above.
Since then the workaround has changed (TopoPhaseRemoval after Deburst and Subset, because
the 5 m DSM over the whole swath made SNAP run out of memory). Optional follow-up comment:

````markdown
Update on our workaround: we now use the order of the original SNAP2StaMPS graphs. The
Interferogram step only removes the flat-earth phase; after TOPSAR-Deburst and Subset,
TopoPhaseRemoval removes the topographic phase and adds the elevation and per-pixel
lat/lon bands for StampsExport:

```python
gpt.interferogram(
    subtract_flat_earth_phase=True,
    subtract_topographic_phase=False,
    include_coherence=False,
)
# ... TOPSAR-Deburst and Subset to the area of interest ...
gpt.topo_phase_removal(
    dem_name="External DEM",
    external_dem_file=dem_file,
    external_dem_no_data_value=no_data,
    output_elevation_band=True,
    output_lat_lon_bands=True,
)
```

This way the high-resolution DEM is only needed for the subset: with a 5 m city DSM
over the whole swath, SNAP ran out of memory in Back-Geocoding (6 GB heap).

A correction to "Related": only the Interferogram step has an EGM option. SNAP's
Back-Geocoding and TopoPhaseRemoval have none and always add the EGM96 geoid to an
external DEM (senbox-org/microwave-toolbox#…), so an ellipsoidal DEM has to be converted
to geoid heights first.
````

### S2 · Title: `snap2stamps recipe: AddStampsLatLonBands builds lat/lon from the tie-point grids – which lat/lon reaches StampsExport?`

````markdown
**Environment**
- sarpyx 1.0.1 (PyPI), ESA SNAP 14.0.0
- The code in question is unchanged on `main` (2026-12-10).

**What we see in the code**

1. The recipe's Interferogram step uses `output_lat_lon=True`, so SNAP computes
   `orthorectifiedLat` / `orthorectifiedLon` for every pixel with the DEM.
2. After Deburst and AddElevation, the step `AddStampsLatLonBands`
   (`GPT.stamps_lat_lon_bands`) creates bands with the **same names** using BandMaths
   with the expressions `latitude` and `longitude`, i.e. the product's tie-point grids
   (interpolated from the coarse annotation geolocation grid), and joins them to the
   product with BandMerge.

I could not tell from the code which bands end up in the StaMPS export:
- if BandMerge keeps the first band of a given name, the step does nothing (then it
  could be removed);
- if the tie-point bands replace the DEM-based ones, StaMPS gets positions interpolated
  from the geolocation grid instead of the per-pixel, DEM-based ones. These are not the
  same geolocation as the topographic phase that was removed, which matters for
  elevated targets (buildings, hills).

The same question applies to `AddElevation` after `output_elevation=True`.

**Question / suggestion**

Could you clarify which bands StampsExport receives? If it is the tie-point version,
I would suggest dropping `AddStampsLatLonBands` (and `AddElevation`) and keeping the
Interferogram operator's `orthorectifiedLat/Lon` and `elevation` bands.

We have not measured the difference ourselves; our pipeline uses only the
Interferogram operator's bands.
````

**Posted** as [sarpyx #47](https://github.com/ESA-PhiLab/sarpyx/issues/47). Its last sentence
is outdated: the pipeline now takes elevation and lat/lon from TopoPhaseRemoval. Optional
follow-up comment:

````markdown
A small correction to the last sentence: our pipeline now takes the elevation and lat/lon
bands from TopoPhaseRemoval (`outputElevationBand`, `outputLatLonBands`, run after Deburst
and Subset), not from the Interferogram operator. Both are computed per pixel with the
DEM, so the question about the recipe's tie-point bands stands.
````

### S3 · Title: `topsar_split: add SNAP 14's enableSingleSwathMode (needed for SAFEs merged from burst products, e.g. by phidown)`

````markdown
**Environment**
- sarpyx 1.0.1 (PyPI), ESA SNAP 14.0.0, phidown 0.1.33
- The code in question is unchanged on `main` (2026-12-10).

**What happens**

A SAFE assembled from CDSE burst products with
`phidown.s1_burst_merge.merge_burst_safes` contains a single sub-swath. SNAP 14's
TOPSAR-Split rejects it with

```
Source product should be multi sub-swath SLC burst product
```

unless its new parameter `enableSingleSwathMode` is `true`. `GPT.topsar_split()` only
passes `subswath`, `selectedPolarisations`, `firstBurstIndex`, `lastBurstIndex` and
`wktAoi`, so there is no way to set it. As a result, the two Φ-lab tools do not work
together out of the box (phidown burst merge → sarpyx split), and the snap2stamps
recipe cannot run on burst products.

**Expected**

A parameter such as `enable_single_swath_mode: bool = False` in `topsar_split()` (and
in the recipes that call it), passed as `-PenableSingleSwathMode=true`. A general way
to pass extra operator parameters would also solve this and similar cases (see the
next issue on `externalDEMApplyEGM`).

**Workaround we use**

Our own graph Read → TOPSAR-Split (`<enableSingleSwathMode>true</enableSingleSwathMode>`)
→ Apply-Orbit-File → Write, run with `GPT.run_graph()`.
````

**Posted** as [sarpyx #48](https://github.com/ESA-PhiLab/sarpyx/issues/48). Its "see the next
issue on `externalDEMApplyEGM`" points to S4, which was withdrawn (the parameter is missing
in SNAP, see M2). Not worth a comment on its own; mention it if the issue gets a reply.

---

## pystamps — https://github.com/ESA-PhiLab/pystamps/issues/new

Context sentence that fits at the top of all four pystamps issues (optional):
*"We run pystamps steps 1–8 on a SNAP → `mt_prep_snap` dataset (Sentinel-1, 208 dates,
single reference) without MATLAB."*

### Y1 · Title: `Fallback parameters without parms.mat differ from StaMPS defaults (select_method, weeding, unwrapping, ...)`

````markdown
**Environment**
- pystamps-insar 0.1.2 (PyPI), compared with StaMPS 4.1-beta (`matlab/ps_parms_default.m`, commit c159eb8)
- The code in question is unchanged on `main` (2026-12-10).

**What happens**

In StaMPS, `mt_prep_snap` / `mt_prep_gamma` create `parms.mat` by calling MATLAB
(`ps_parms_initial.m` → `ps_parms_default.m`). Without MATLAB, which is the use case
of pystamps, that call fails and there is no `parms.mat`. pystamps then uses its own
fallback values (`raw.get(name, default)` in `pipeline/ported.py`), and many of them
differ from StaMPS' defaults for PS processing (`small_baseline_flag = 'n'`):

| Parameter | StaMPS 4.1-beta (PS) | pystamps fallback |
| --- | --- | --- |
| `select_method` | `'DENSITY'` | `'PERCENT'` |
| `density_rand` | 20 | 1 |
| `percent_rand` | 20 | 1 |
| `gamma_change_convergence` | 0.005 | 1e-4 |
| `gamma_max_iterations` | 3 | 25 |
| `max_topo_err` | 20 | 15 (step 8) |
| `weed_time_win` | 730 | 360 |
| `weed_standard_dev` | 1.0 | π |
| `weed_max_noise` | inf | π |
| `weed_neighbours` | `'n'` | `'y'` |
| `scla_deramp` | `'n'` | `'y'` |
| `unwrap_grid_size` | 200 | 20 |
| `unwrap_time_win` | 730 | 36 |

(Collected from the `get(..., default)` calls; some may only be used in certain code
paths.) So a MATLAB-free run silently gives different PS and different results than
StaMPS on the same data.

**Expected**

The same results as StaMPS when no parameters are set.

**Suggestion**

- Use StaMPS' `ps_parms_default` values (PS and SB branches) as the fallbacks, in one
  place.
- Log a warning when `parms.mat` is missing.
- Optionally a command that writes `parms.mat` with the defaults (replacing the MATLAB
  call of `mt_prep_*`), so users can see and edit them.

**Workaround we use**

We write `parms.mat` ourselves (scipy `savemat`) with the values of
`ps_parms_default.m`, plus `lambda` and `heading` from the reference `.rslc.par`,
before starting pystamps.
````

### Y2 · Title: `Step 8 (stage8_filter_scn) does not estimate the spatially correlated noise – no scn2.mat`

````markdown
**Environment**
- pystamps-insar 0.1.2 (PyPI), compared with StaMPS 4.1-beta
- The code in question is unchanged on `main` (2026-12-10).

**What happens**

In StaMPS, step 8 is `ps_scn_filt` (and `ps_scn_filt_krig`): it estimates the
spatially correlated, temporally uncorrelated noise of each interferogram (mostly
atmosphere and orbit errors) and writes `scn2.mat`, which `ps_plot('v-dso')` and the
"-s" products subtract.

pystamps' `stage8_filter_scn` (`pipeline/ported.py`) calls steps 6 and 7 again if
needed, then writes `mean_v.mat` and an unwrapping-noise model. It writes no `scn2.mat`, and
`scn_wavelength`, `scn_time_win` and `scn2` appear nowhere in the package. The name
suggests StaMPS' step 8, but the atmosphere filter is missing, so time series compared
with StaMPS' "-s" products differ.

**Expected**

Either an implementation of `ps_scn_filt` (writing `scn2.mat`), or documentation that
pystamps' step 8 differs from StaMPS' step 8 and that no SCN estimate is produced.

**Workaround we use**

We ported `ps_scn_filt.m` to Python/numpy and apply it in our export (same
parameters; the spatial Gaussian is computed on a grid; `scn_deramp_ifg` and kriging
are not supported). Happy to share it if it helps.
````

### Y3 · Title: `Step 2 cache folder is fixed to ~/.cache/pystamps (not configurable)`

````markdown
**Environment**
- pystamps-insar 0.1.2 (PyPI)
- The code in question is unchanged on `main` (2026-12-10).

**What happens**

`_stage2_random_hist_cache_root()` in `pipeline/ported.py` returns
`Path.home() / ".cache" / "pystamps" / "stage2_random_hist"`. It cannot be changed
and ignores `XDG_CACHE_HOME`. For our dataset the cache grew to about 0.5 GB. On
clusters the home folder often has a small quota, and runs on different datasets
share one cache.

**Suggestion**

Honour `XDG_CACHE_HOME`, and add an environment variable (e.g. `PYSTAMPS_CACHE_DIR`)
or a runtime option for the cache folder. Documenting what is cached and when it can
be deleted would also help.

**Workaround we use**

We start pystamps with `HOME=<run folder>/pystamps_home`, so the cache stays in the
run folder.
````

### Y4 · Title: `Step 4 (weeding) needs >23 GB for one patch of ~148k PS × 207 interferograms; patch steps run all patches at once`

````markdown
**Environment**
- pystamps-insar 0.1.2 (PyPI), native kernels
- 16 cores, 23 GB RAM (WSL2)

**What happens**

Single-reference PS dataset, 208 dates (207 interferograms), one patch with about
148,000 PS after step 3. Step 4 (`stage4_weed_ps` → `stage4_edge_stats` kernel)
needed more than the 23 GB of the machine; the machine (WSL) crashed twice, without
a Python `MemoryError`.

As far as we can see, the kernel builds complex128 arrays of size
`n_edges × n_ifg` at once (e.g. `dph_space = ph[b, :] * conj(ph[a, :])`), not in
chunks; for a Delaunay network with n_edges ≈ 3 × n_ps that is about
444,000 × 207 × 16 B ≈ 1.5 GB per array, plus per-thread buffers.

In addition, `runtime.cpu_workers` runs the patch steps (3–5) of **all** patches at
the same time in separate processes. Splitting the data into more patches therefore
does not lower the peak memory, unless `cpu_workers = 1`, which makes step 3 (one core
per patch, little memory, the slowest step) run one patch at a time too.

**Suggestions**

1. Process edges in chunks in step 4 (as `chunk_edges` already does in other steps).
2. Estimate the memory need before the large allocations and stop with a clear
   message if it is too much.
3. Let the number of parallel patches be set per step (e.g. many patches in step 3,
   one in step 4).

**Workaround we use**

2 × 2 patches; pystamps is started once per group of steps: step 3 with all patches at
once, the other steps with `cpu_workers = 1`. Each start gets an address-space limit
(`RLIMIT_AS`), so a step that needs too much memory fails with an error instead of
crashing the machine. Step 4 then needs about 1 minute per patch.

**Measured later (2026-12-17)**: on synthetic data the native `stage4_edge_stats` kernel
needs about 7.8 + 1.6 × threads arrays of `n_edges × n_ifg × 8 B` (1, 2 and 4 threads
measured). With all 16 threads a patch of 75,000 PS (225,000 edges) went over a 17.4 GB
limit; with `PYTHON_CPU_COUNT=4` a patch of 148,000 PS fitted (about 4.7 min).
````

### Y5 · Title: `Step 5 (merge of the patches) keeps about three copies of all patch data in memory`

````markdown
**Environment**
- pystamps-insar 0.1.2 (PyPI), native kernels
- 16 cores, 23 GB RAM (WSL2)

**What happens**

Single-reference PS dataset, 208 dates, 40 patches with about 1.04 million PS after
step 4 (the whole of Vienna). The per-patch step-5 files add up to 8.1 GB. The merge
(`stage5_merge_and_ifgstd`) stopped at a 17.4 GB address-space limit:
`Unable to allocate 1.40 GiB for an array with shape (904772, 208) and data type complex64`.

As far as we can see, `stage5_merge_and_ifgstd` holds at the same time
- all patch bundles (`_load_stage5_patch_bundle` for every patch, kept in `bundles`),
- the selected rows of every patch (`ph_chunks`, `rc_chunks`, ... via `[keep_patch]`, copies),
- the concatenated arrays (`_concat_rows`), and later the selections of
  `_apply_selector_all`,

so about three copies of all patch data, plus complex128 temporaries for `ifg_std`.
Measured on 10 of the patches (69,000 candidates, 208 dates): 2.7 GB peak resident
memory in step 5, against at most 1.5 GB in each of steps 6, 7 and 8, i.e. about
35 kB per candidate.

**Suggestions**

1. Free each bundle after its rows have been taken (e.g. load, select and append patch
   by patch, and drop the bundle), and the chunk lists after the concatenation.
2. Preallocate the merged arrays once the number of kept PS per patch is known, and
   fill them patch by patch instead of keeping chunk lists.
3. Compute `ifg_std` in chunks of PS.

**Workaround we use**

The merged steps 5–8 run in 4 parts along range, each part a StaMPS folder with links
to a group of patch columns (325,000 candidates at most). The 50-pixel patch overlap
gives the neighbouring parts shared PS, and our export aligns the parts on them (one
offset per date, one for the DEM error, one for the velocity) and joins them. Parts of
one patch column (~4.9 km) need `unwrap_gold_n_win: 16` in step 6.
````

---

### Y6 · Title: `Errors of the merged steps 5-8 are reported as "merged execution is not yet fully ported"`

````markdown
**Environment**
- pystamps-insar 0.1.2 (PyPI)

**What happens**

A PS dataset of one patch column (~4.9 km wide) fails in step 6 because the unwrapping
grid (200 m cells) is narrower than the prefilter window, like in StaMPS. pystamps reports:

```
Stage 6 (Unwrap phase) merged execution is not yet fully ported. Expected output: phuw2.mat.
Minimum resampled grid dimension (23) is smaller than prefilter window (32)
```

and steps 7 and 8 then fail with the same text ("Stage 7 (Calculate SCLA) merged
execution is not yet fully ported. ... Minimum resampled grid dimension (23) ...").
`pipeline/stages.py` turns every `PortedStageError` of a merged stage into this message,
also errors that are checks of the input or the parameters.

**Suggestions**

1. Keep "not yet fully ported" for the missing implementations ("No ported merged
   implementation for stage N") and report other errors as they are, e.g. with a hint
   to `unwrap_grid_size` / `unwrap_gold_n_win` for this check.
2. Do not run the later steps after a failed step (or say that they were skipped because
   of it).
````

---

## SNAP Microwave Toolbox — https://github.com/senbox-org/microwave-toolbox/issues/new

### M1 · Title: `StampsExport / Gamma writer: .par files contain pixel spacings rounded to integers and near = centre = far range`

````markdown
**Environment**
- ESA SNAP 14.0.0 (Microwave Toolbox), Sentinel-1 IW SLC, StampsExport (PSI format)
- The code in question is unchanged on `master` (2026-12-10).

**What happens**

StampsExport writes the `rslc/*.rslc.par` files with the Gamma writer
(`sar-io/src/main/java/eu/esa/sar/io/gamma/header/HeaderWriter.java`):

```java
// line 109-110
... HEADER_KEY_RANGE_PIXEL_SPACING + sep + absRoot.getAttributeInt(AbstractMetadata.range_spacing) ...
... HEADER_KEY_AZIMUTH_PIXEL_SPACING + sep + absRoot.getAttributeInt(AbstractMetadata.azimuth_spacing) ...
// line 117-119: near, centre and far range all use slant_range_to_first_pixel
... HEADER_KEY_NEAR_RANGE_SLC   + sep + absRoot.getAttributeString(AbstractMetadata.slant_range_to_first_pixel) ...
... HEADER_KEY_CENTER_RANGE_SLC + sep + absRoot.getAttributeString(AbstractMetadata.slant_range_to_first_pixel) ...
... HEADER_KEY_FAR_RANGE_SLC    + sep + absRoot.getAttributeString(AbstractMetadata.slant_range_to_first_pixel) ...
```

Result for an S1 IW1 product with `range_spacing = 2.329562` and
`azimuth_spacing = 13.93431` in its metadata:

```
range_pixel_spacing:	2	m
azimuth_pixel_spacing:	14	m
near_range_slc:	842454.0902265916	m
center_range_slc:	842454.0902265916	m
far_range_slc:	842454.0902265916	m
```

**Why it matters**

StaMPS (`ps_load_initial_gamma.m`) and pystamps compute the slant range and look
angle of every pixel from `near_range_slc + column × range_pixel_spacing`, and use
`center_range_slc` as the mean range. With 2 m instead of 2.33 m the range is off by
14 %, i.e. up to several km at the far edge of a full sub-swath, and the mean range is
the near range. For a small subset (a few km) the effect is negligible; for full-swath
exports it changes the look angles used in the DEM error estimate.

**Expected**

- spacings written as floating-point values (`getAttributeDouble`);
- `center_range_slc` and `far_range_slc` computed from the near range, the number of
  range samples and the range spacing
  (`near + (n_samples - 1) / 2 × spacing` and `near + (n_samples - 1) × spacing`).
````

### M2 · Title: `Back-Geocoding and TopoPhaseRemoval: no externalDEMApplyEGM parameter – the EGM96 geoid is always added to an external DEM`

````markdown
**Environment**
- ESA SNAP 14.0.0 (Microwave Toolbox), Sentinel-1 IW SLC, Back-Geocoding and TopoPhaseRemoval
  with an external DEM
- The code in question is unchanged on `master` (2026-12-10).

**What happens**

Both operators read an external DEM without telling the DEM reader whether to add the
geoid. TopoPhaseRemoval (`jlinda/jlinda-nest/src/main/java/org/jlinda/nest/gpf/SubtRefDemOp.java`):

```java
// line 217-219
if (externalDEMFile != null) { // if external DEM file is specified by user
    dem = new FileElevationModel(externalDEMFile, resampling.getName(), externalDEMNoDataValue);
    //((FileElevationModel)dem).applyEarthGravitionalModel(true);
```

Back-Geocoding (`sar-op-sentinel1/src/main/java/eu/esa/sar/sentinel1/gpf/BackGeocodingOp.java`):

```java
// line 1159-1160
if (externalDEMFile != null) { // if external DEM file is specified by user
    dem = new FileElevationModel(externalDEMFile, demResamplingMethod, externalDEMNoDataValue);
```

`FileElevationTile` adds the EGM96 geoid by default (`useDEMGravitationalModel = true`),
and neither operator has a parameter to turn that off: `gpt TopoPhaseRemoval -h` and
`gpt Back-Geocoding -h` show `externalDEMFile` and `externalDEMNoDataValue`, but no
`externalDEMApplyEGM`. Interferogram and Terrain-Correction do have it.

So an external DEM with heights above the WGS84 ellipsoid (e.g. a national airborne-laser
DSM) gets the geoid added. With a 5 m ellipsoidal DSM of Vienna, the `elevation`
band written by TopoPhaseRemoval was 44.85 m (median over ~250,000 PS) above the DSM,
which is the EGM96 undulation there. No warning is given, and the operator help does not
say that external DEM heights are taken as heights above the geoid.

**Why it matters**

In TopoPhaseRemoval, the elevation and lat/lon bands are computed for heights ~45 m too high. A target that is
45 m too high is placed 45 m / tan(incidence) ≈ 65 m too far from the satellite in ground
range, and StampsExport passes these heights and positions on to StaMPS. We measured such
a shift (~65 m, by cross-correlating our PS with the EGMS points) in an earlier run that
had the same double geoid. The phase is hardly affected, because the offset is nearly the
same everywhere and cancels when the phases are referenced, so nothing in the
interferograms shows the error. In Back-Geocoding the effect on the coregistration is far
below a pixel, but the same DEM is read in two ways within one workflow when the
Interferogram step is told not to apply the geoid.

**Expected**

A parameter `externalDEMApplyEGM` in both operators (default `true`, so existing graphs
behave as before), used as in `InterferogramOp` (lines 2835–2836):

```java
dem = new FileElevationModel(externalDEMFile, resampling.getName(), externalDEMNoDataValue);
((FileElevationModel) dem).applyEarthGravitionalModel(externalDEMApplyEGM);
```

plus the checkbox in the operator UIs, as in the Interferogram dialog.

**Workaround we use**

We convert the external DEM to EGM96 geoid heights before SNAP reads it (ellipsoid height
minus the undulation, bilinear from SNAP's own `auxdata/dem/egm96/ww15mgh_b.zip`), so that
SNAP's addition gives back the ellipsoid heights. After that, the exported elevation
matches the DSM (median difference −0.07 m).
````

---

## StaMPS — https://github.com/dbekaert/StaMPS/issues/new (+ pull request)

### T1 · Title: `calamp / selpsc_patch / selsbc_patch: byte-swap functions declared int without return – swap removed by GCC 15 at -O3`

````markdown
**Environment**
- StaMPS 4.1-beta, commit c159eb8 (master)
- g++ 15.3.0 (conda-forge), `make` with the repository's Makefile (`g++ -O3 -std=c++11`)
- Input: SNAP 14 StampsExport (big-endian SLCs), run with `mt_prep_snap`

**What happens**

`calamp` reports `Mean amplitude = inf` for the SLCs (0 for the master),
no PS candidates are selected, and `selpsc_patch` crashes.

**Cause**

In `src/calamp.c`, `src/selpsc_patch.c` and `src/selsbc_patch.c` the byte-swap helpers
(`cshortswap`, `shortswap`, `cfloatswap`, `floatswap`, `longswap`) are declared `int`
but have no `return` statement. The files are compiled as C++, where flowing off the
end of a non-void function is undefined behaviour. GCC 15 at `-O3` treats that path as
unreachable and the swap is not done, so the big-endian data is read with the wrong
byte order. The return values are never used.

**Fix**

Declare the helpers `void` (patch in PR #…), e.g.

```bash
sed -i -E 's/^int ((c?short|c?float|long)swap)\(/void \1(/' src/calamp.c src/selpsc_patch.c src/selsbc_patch.c
```

With this change `calamp` gives finite mean amplitudes and `mt_prep_snap` selects the
expected candidates (~148,000 for our 208-image Sentinel-1 stack).
````

**How to open the pull request** (StaMPS is inactive, so the PR is the useful part):

1. Fork https://github.com/dbekaert/StaMPS on GitHub and clone your fork.
2. `git switch -c fix-byteswap-void`
3. Run the `sed` command above in the repository root (changes 10 lines in 3 files;
   check with `git diff`: only `int ...swap(` → `void ...swap(`).
4. `git commit -am "Declare byte-swap helpers void (undefined behaviour with modern GCC)"`
   and push to your fork.
5. Open the PR against `dbekaert/StaMPS` `master`, paste the issue text above, and
   link the issue (and put the PR number into the issue).

Do this in a separate clone, not in `third_party/StaMPS`: that checkout is managed by
`scripts/install_stamps_tools.sh`.

---

## Not worth posting

- **K6 – `mt_prep_snap` calls MATLAB** (lines 129/131, `ps_parms_initial.m`). Without
  MATLAB it prints "matlab: Command not found" and continues; without the variable
  `STAMPS`, tcsh stops that line with "STAMPS: Undefined variable" (also harmless). StaMPS
  is inactive and StaMPS is MATLAB software, so this is expected there. The real
  problem (pystamps' fallbacks when `parms.mat` is missing) is covered by Y1.
- **Python 3.14 "forkserver"**: not a tool issue (see the README).
- **S4 – `topsar_coregistration` lacks `external_dem_apply_egm`** (draft withdrawn on
  2026-12-10): SNAP 14's Back-Geocoding operator has no `externalDEMApplyEGM` parameter
  (`gpt Back-Geocoding -h`), so sarpyx cannot pass one. The problem is SNAP's and is
  covered by M2. Once SNAP has the parameter, sarpyx can add it.

## CDSE — https://forum.dataspace.copernicus.eu (or the CDSE help desk)

Not GitHub: the catalogue and the burst service are run by CDSE.

How it was found: `snap_stamps/bursts.py` reads date, burst ID, swath and polarization
from the zip names, and the platform from the SAFE inside. The SAFE folder in
`S1A_SLC_20200106T164220_154935_IW1_VV_152540.zip` is `S1B_SLC_…_152540.SAFE` (annotation
`missionId` S1B, manifest `safe:number` B). Checked on 2026-12-10: the zips were
downloaded by InSAR_pipeline_new (`psi_pipeline/burst_download.py`), which names a zip
after the catalogue `Name` and checks the content against `PlatformSerialIdentifier`, so
the data are right and only the catalogue name is wrong. All 1,922 local zips are named
`S1A_…`, of them 356 S1B, 296 S1C and 106 S1D. phidown sends the same request
(`Bursts(<Id>)/$value`) but names the zip after the burst service's `Content-Disposition`
header. The example burst downloaded again with phidown (2026-12-10) is named
`S1B_SLC_…_152540.zip`, i.e. correctly, and all its files have the same size and CRC-32 as
in the InSAR_pipeline_new zip (the zips differ only in the zip timestamps). So both
downloaders get the same data, and only the catalogue `Name` is wrong.

### C1 · Title: `Burst catalogue: "Name" always starts with "S1A", also for S1B, S1C and S1D bursts`

````markdown
**What happens**

In the OData `Bursts` collection, the `Name` of every burst starts with `S1A-SLC-…`,
whatever satellite acquired it. `PlatformSerialIdentifier` and `ParentProductName` are
correct, and so are the file name the burst service sends with the download
(`Content-Disposition`) and the SAFE folder inside the zip.

Example (Id `38b1fdf9-a586-48dd-a5a6-cff0456d9b49`):

| Field | Value |
| --- | --- |
| `Name` | `S1A-SLC-20200106T164220-154935-IW1-VV-152540` |
| `PlatformSerialIdentifier` | `B` |
| `ParentProductName` | `S1B_IW_SLC__1SDV_20200106T164212_20200106T164239_019699_0253DC_1D49.SAFE` |
| File name of the download (`Content-Disposition`) | `S1B_SLC_20200106T164220_154935_IW1_VV_152540.zip` |
| SAFE folder in the zip | `S1B_SLC_20200106T164220_154935_IW1_VV_152540.SAFE` (annotation `missionId` S1B) |

For burst 154935 IW1 VV (relative orbit 73), all 575 bursts from 2014 to 2026 have a
`Name` starting with `S1A`: 157 of them are S1B, 51 S1C and 19 S1D. We see the same for
other burst IDs.

To reproduce:

```
https://catalogue.dataspace.copernicus.eu/odata/v1/Bursts?$filter=BurstId eq 154935 and SwathIdentifier eq 'IW1' and PolarisationChannels eq 'VV' and PlatformSerialIdentifier eq 'B'&$top=5
```

**Why it matters**

Tools name the downloaded files after `Name`, so S1B, S1C and S1D bursts look like S1A
data. Anything that takes the satellite from the file name then goes wrong, for example
the choice of the orbit file (S1A orbits for S1B data), or a filter by platform.

**Expected**

The `Name` starts with the satellite of the burst (`S1B-SLC-…`, `S1C-SLC-…`, `S1D-SLC-…`),
as the download's file name and the SAFE folder in the zip do.
````
