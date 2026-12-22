"""Pipeline configuration: load the YAML config file into typed dataclasses.

One YAML file describes a full run. Every section maps to one dataclass below;
see ``config/example.yaml`` for a documented example of every option. Unknown
options are rejected, so a typo cannot silently fall back to a default.
"""

import datetime
import re
from dataclasses import MISSING, dataclass, field, fields
from pathlib import Path
from typing import Optional

import yaml

from .stamps_parameters import STAMPS_PS_DEFAULTS

# SNAP always adds its EGM96 geoid to an external DEM: right for egm96 (SRTM) and, within
# decimetres, egm2008 (Copernicus DEM tiles); ellipsoidal DEMs are converted first (dem_crop.py).
VALID_VERTICAL_DATUMS = ("egm2008", "egm96", "ellipsoid")
VALID_SWATHS = ("IW1", "IW2", "IW3")
VALID_POLARIZATIONS = ("VV", "VH", "HH", "HV")
PYSTAMPS_FIRST_STEP, PYSTAMPS_LAST_STEP = 1, 8
VALID_PYSTAMPS_KERNELS = ("native", "python")
DATE_PATTERN = re.compile(r"^\d{8}$")


class ConfigError(ValueError):
    """Raised when the configuration file is incomplete or inconsistent."""


@dataclass
class PathsConfig:
    """Input data and working directory locations."""

    burst_dir: Path          # CDSE burst zips, searched recursively
    orbit_dir: Path          # precise orbit files (*.EOF)
    dem_file: Path           # external DEM (GeoTIFF, lat/lon) covering the bursts
    dem_vertical_datum: str  # egm2008, egm96 or ellipsoid (required: files rarely state it)
    work_dir: Path


@dataclass
class AoiConfig:
    """Area of interest: ``bbox`` = [south, north, west, east] (degrees) or a vector ``file``."""

    bbox: Optional[list] = None
    file: Optional[Path] = None
    buffer_m: float = 500.0


@dataclass
class StackConfig:
    """Which bursts and dates form the stack.

    ``swaths`` are one or more neighbouring sub-swaths (e.g. [IW1] or [IW1, IW2]);
    several swaths are merged by SNAP's TOPSAR-Merge before the AOI subset.
    ``burst_ids`` are the ESA burst IDs used in every swath and must be consecutive;
    at least two are needed, because ESD measures the azimuth shift in the burst overlap.
    """

    swaths: list
    burst_ids: list
    start_date: str
    end_date: str
    relative_orbit: Optional[int] = None   # only needed for downloads
    polarization: str = "VV"
    reference_date: Optional[str] = None   # default: date nearest the middle of the period
    exclude_dates: list = field(default_factory=list)


@dataclass
class DownloadConfig:
    """Download missing bursts from CDSE with phidown (credentials: CDSE_USERNAME / CDSE_PASSWORD)."""

    enabled: bool = False


@dataclass
class SnapConfig:
    """ESA SNAP (gpt) settings for the coregistration and StaMPS export."""

    gpt: Path = Path("~/esa-snap14/bin/gpt")
    memory: str = "8G"              # Java heap per gpt call (-Xmx)
    threads: int = 8                # threads per gpt call (-q)
    cache_size: str = "4G"          # SNAP tile cache per gpt call (-c)
    parallel_pairs: int = 2         # secondary dates processed at the same time
    esd: bool = True                # Enhanced Spectral Diversity (azimuth coregistration)
    keep_intermediate: bool = False  # keep the per-date SNAP products after the export
    timeout_seconds: int = 7200     # per gpt call


@dataclass
class StampsConfig:
    """PS candidate selection (mt_prep_snap) and StaMPS parameters.

    ``parameters`` overrides StaMPS defaults by their StaMPS names (see
    ``stamps_parameters.STAMPS_PS_DEFAULTS``); they end up in ``parms.mat``.
    """

    da_threshold: float = 0.4       # amplitude dispersion threshold for candidates
    range_patches: int = 1
    azimuth_patches: int = 1
    range_overlap: int = 50
    azimuth_overlap: int = 50
    # Delete the exported images (rslc/*.rslc, diff0/*.diff) once mt_prep_snap has extracted
    # the candidates: only mt_prep_snap reads them; pystamps needs just their .par/.base files.
    # Saves most of the space of a large AOI, but the prep step can then only be repeated
    # after the snap step was repeated (see stamps_prep.py).
    delete_images_after_prep: bool = False
    parameters: dict = field(default_factory=dict)


@dataclass
class PystampsConfig:
    """How pystamps runs StaMPS steps 1-8."""

    start_step: int = PYSTAMPS_FIRST_STEP
    end_step: int = PYSTAMPS_LAST_STEP
    kernels: str = "native"   # native = compiled Rust kernels of pystamps-insar, python = reference code
    cpu_workers: int = 0      # CPU threads of pystamps and its Rust kernels; 0 = all CPUs
    parallel_patches: int = 4  # patches processed at the same time in step 3 (one core, little memory each)
    # Upper limit for the memory (address space) of the pystamps process, in GB. A step
    # that needs more stops with an error instead of exhausting the machine (on WSL that
    # crashes the whole Linux VM; in a container the process would be killed). None = 75 % of
    # the RAM, or of the container's memory limit if that is lower.
    memory_limit_gb: float | None = None
    # Steps 5-8 (merge of the patches and everything after it) in this many parts along
    # range, each with a share of the PS; the export aligns and joins them
    # (stamps_parts.py). 1 = one dataset. More parts need less memory.
    merge_parts: int = 1


@dataclass
class ExportConfig:
    """Options of the export step (``ps_export.py``)."""

    # Remove the atmosphere (spatially correlated noise) from the time series, like
    # StaMPS step 8; its parameters are scn_wavelength and scn_time_win in stamps.parameters.
    atmosphere_filter: bool = True


@dataclass
class ComparisonConfig:
    """Comparison with EGMS (method of the ADUCAT validation, see ``egms_comparison.py``)."""

    egms_file: Optional[Path] = None
    velocity_column: str = "VEL_20200101_20241231"   # EGMS column to compare with
    grid_size_m: float = 40.0
    stable_tolerance_mm_yr: float = 1.0
    stable_min_points: int = 2


@dataclass
class StorageConfig:
    """Disk space guard (see ``storage.py``)."""

    min_free_gb: float = 30.0
    # Upper limit for the size of the run folder (GB), checked before every step and every
    # SNAP date. Needed where the free space that df reports is not the real limit (WSL:
    # the virtual disk can grow only as far as the Windows disk allows). None = no limit.
    max_run_gb: Optional[float] = None


@dataclass
class PipelineConfig:
    """Complete pipeline configuration."""

    paths: PathsConfig
    aoi: AoiConfig
    stack: StackConfig
    download: DownloadConfig = field(default_factory=DownloadConfig)
    snap: SnapConfig = field(default_factory=SnapConfig)
    stamps: StampsConfig = field(default_factory=StampsConfig)
    pystamps: PystampsConfig = field(default_factory=PystampsConfig)
    export: ExportConfig = field(default_factory=ExportConfig)
    comparison: ComparisonConfig = field(default_factory=ComparisonConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)

    @property
    def log_dir(self):
        """Folder with the pipeline log, storage log and versions."""
        return self.paths.work_dir / "logs"

    @property
    def snap_dir(self):
        """Folder with the SNAP products (reference product, per-date work folders)."""
        return self.paths.work_dir / "snap"

    @property
    def stamps_dir(self):
        """StaMPS dataset: SNAP export (rslc, diff0, geo, dem), PATCH_* and pystamps outputs."""
        return self.paths.work_dir / "stamps"

    @property
    def results_dir(self):
        """Exported points and comparison results."""
        return self.paths.work_dir / "results"


def _normalize_date(value, option):
    """Return a date option as 'YYYYMMDD' text; YAML may give an int, text or a date."""
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.strftime("%Y%m%d")
    text = str(value).replace("-", "")
    if not DATE_PATTERN.match(text):
        raise ConfigError(f"{option} must be a date YYYYMMDD, got {value!r}")
    try:
        datetime.datetime.strptime(text, "%Y%m%d")  # rejects impossible dates like 20201332
    except ValueError as error:
        raise ConfigError(f"{option} is not a valid date: {value!r}") from error
    return text


def _to_path(value):
    """Return a config path as absolute Path (``~`` expanded, relative to the current folder)."""
    return Path(value).expanduser().resolve() if value is not None else None


def _build_section(cls, values, name):
    """Create dataclass ``cls`` from the YAML mapping of section ``name``.

    Raises
    ------
    ConfigError
        For unknown options or missing required options.
    """
    values = values or {}
    if not isinstance(values, dict):
        raise ConfigError(f"Section '{name}' must be a mapping")
    known = {item.name for item in fields(cls)}
    unknown = sorted(set(values) - known)
    if unknown:
        raise ConfigError(f"Unknown option(s) in '{name}': {', '.join(unknown)}")
    missing = [item.name for item in fields(cls)
               if item.default is MISSING and item.default_factory is MISSING and item.name not in values]
    if missing:
        raise ConfigError(f"Missing required option(s) in '{name}': {', '.join(missing)}")
    return cls(**values)


def _validate(config):
    """Check values that would otherwise only fail late in the pipeline."""
    paths, stack = config.paths, config.stack
    for option in ("burst_dir", "orbit_dir", "dem_file"):
        path = getattr(paths, option)
        if not path.exists():
            raise ConfigError(f"paths.{option} does not exist: {path}")
    if paths.dem_vertical_datum not in VALID_VERTICAL_DATUMS:
        raise ConfigError(f"paths.dem_vertical_datum must be one of {VALID_VERTICAL_DATUMS}")
    if config.aoi.bbox is None and config.aoi.file is None:
        raise ConfigError("Set aoi.bbox ([south, north, west, east]) or aoi.file")
    if config.aoi.bbox is not None:
        if len(config.aoi.bbox) != 4:
            raise ConfigError("aoi.bbox must be [south, north, west, east]")
        south, north, west, east = config.aoi.bbox
        if not (south < north and west < east):
            raise ConfigError("aoi.bbox must be [south, north, west, east] with south < north, west < east")
    _check_swaths(stack)
    if stack.polarization not in VALID_POLARIZATIONS:
        raise ConfigError(f"stack.polarization must be one of {VALID_POLARIZATIONS}")
    ids = sorted(int(burst_id) for burst_id in stack.burst_ids)
    if not ids:
        raise ConfigError("stack.burst_ids is empty")
    if len(ids) < 2 and config.snap.esd:
        raise ConfigError("ESD needs at least two consecutive bursts in stack.burst_ids (or snap.esd: false)")
    if ids != list(range(ids[0], ids[0] + len(ids))):
        raise ConfigError(f"stack.burst_ids must be consecutive, got {ids}")
    stack.burst_ids = ids
    if stack.start_date > stack.end_date:
        raise ConfigError("stack.start_date is after stack.end_date")
    if not PYSTAMPS_FIRST_STEP <= config.pystamps.start_step <= config.pystamps.end_step <= PYSTAMPS_LAST_STEP:
        raise ConfigError("pystamps.start_step/end_step must satisfy 1 <= start <= end <= 8")
    if config.pystamps.kernels not in VALID_PYSTAMPS_KERNELS:
        raise ConfigError(f"pystamps.kernels must be one of {VALID_PYSTAMPS_KERNELS}")
    if config.pystamps.parallel_patches < 1:
        raise ConfigError("pystamps.parallel_patches must be at least 1")
    if config.pystamps.cpu_workers < 0:
        raise ConfigError("pystamps.cpu_workers must be 0 (all CPUs) or a positive number")
    if config.pystamps.memory_limit_gb is not None and config.pystamps.memory_limit_gb <= 0:
        raise ConfigError("pystamps.memory_limit_gb must be positive (or left out for 75 % of the RAM or container limit)")
    if config.pystamps.merge_parts < 1:
        raise ConfigError("pystamps.merge_parts must be at least 1 (1 = one dataset)")
    unknown = sorted(set(config.stamps.parameters) - set(STAMPS_PS_DEFAULTS) - {"lambda", "heading"})
    if unknown:
        raise ConfigError(f"Unknown StaMPS parameter(s) in stamps.parameters: {', '.join(unknown)}")
    if config.snap.parallel_pairs < 1:
        raise ConfigError("snap.parallel_pairs must be at least 1")
    if config.export.atmosphere_filter:
        _check_atmosphere_filter_parameters(config.stamps.parameters)
    if config.storage.max_run_gb is not None and config.storage.max_run_gb <= 0:
        raise ConfigError("storage.max_run_gb must be positive (or left out for no limit)")


def _check_swaths(stack):
    """Check stack.swaths: known names, no duplicates, neighbours only (TOPSAR-Merge needs that).

    Sorts the list in place (IW1 before IW2).
    """
    swaths = stack.swaths
    if not isinstance(swaths, list) or not swaths:
        raise ConfigError("stack.swaths must be a list of sub-swaths, e.g. [IW1] or [IW1, IW2]")
    unknown = [swath for swath in swaths if swath not in VALID_SWATHS]
    if unknown:
        raise ConfigError(f"stack.swaths: {unknown} not in {VALID_SWATHS}")
    if len(set(swaths)) != len(swaths):
        raise ConfigError(f"stack.swaths lists a swath twice: {swaths}")
    positions = sorted(VALID_SWATHS.index(swath) for swath in swaths)
    if positions != list(range(positions[0], positions[0] + len(positions))):
        raise ConfigError(f"stack.swaths must be neighbours (TOPSAR-Merge cannot join {swaths})")
    stack.swaths = [VALID_SWATHS[position] for position in positions]


def _check_atmosphere_filter_parameters(parameters):
    """Refuse StaMPS step-8 options that the export's atmosphere filter does not implement."""
    if parameters.get("scn_deramp_ifg"):
        raise ConfigError("stamps.parameters.scn_deramp_ifg is not supported by export.atmosphere_filter "
                          "(the export removes a plane from every interferogram anyway)")
    if str(parameters.get("scn_kriging_flag", "n")).lower() == "y":
        raise ConfigError("stamps.parameters.scn_kriging_flag 'y' is not supported by export.atmosphere_filter")
    for name in ("scn_wavelength", "scn_time_win"):
        if name in parameters and not float(parameters[name]) > 0:
            raise ConfigError(f"stamps.parameters.{name} must be positive")


def load_config(path):
    """Load and validate the pipeline configuration from a YAML file.

    Parameters
    ----------
    path : str | Path
        YAML file, see ``config/example.yaml``.

    Returns
    -------
    PipelineConfig

    Raises
    ------
    ConfigError
        If the file is missing, has unknown/missing options or inconsistent values.
    """
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    raw = yaml.safe_load(path.read_text()) or {}
    sections = {item.name: item.type for item in fields(PipelineConfig)}
    unknown = sorted(set(raw) - set(sections))
    if unknown:
        raise ConfigError(f"Unknown section(s): {', '.join(unknown)}")

    paths = _build_section(PathsConfig, raw.get("paths"), "paths")
    for option in ("burst_dir", "orbit_dir", "dem_file", "work_dir"):
        setattr(paths, option, _to_path(getattr(paths, option)))
    aoi = _build_section(AoiConfig, raw.get("aoi"), "aoi")
    aoi.file = _to_path(aoi.file)
    if "swath" in (raw.get("stack") or {}):
        raise ConfigError("stack.swath was replaced by stack.swaths, a list: e.g. 'swaths: [IW1]'")
    stack = _build_section(StackConfig, raw.get("stack"), "stack")
    stack.start_date = _normalize_date(stack.start_date, "stack.start_date")
    stack.end_date = _normalize_date(stack.end_date, "stack.end_date")
    if stack.reference_date is not None:
        stack.reference_date = _normalize_date(stack.reference_date, "stack.reference_date")
    stack.exclude_dates = [_normalize_date(value, "stack.exclude_dates") for value in stack.exclude_dates]
    snap = _build_section(SnapConfig, raw.get("snap"), "snap")
    snap.gpt = _to_path(snap.gpt)
    comparison = _build_section(ComparisonConfig, raw.get("comparison"), "comparison")
    comparison.egms_file = _to_path(comparison.egms_file)

    config = PipelineConfig(
        paths=paths,
        aoi=aoi,
        stack=stack,
        download=_build_section(DownloadConfig, raw.get("download"), "download"),
        snap=snap,
        stamps=_build_section(StampsConfig, raw.get("stamps"), "stamps"),
        pystamps=_build_section(PystampsConfig, raw.get("pystamps"), "pystamps"),
        export=_build_section(ExportConfig, raw.get("export"), "export"),
        comparison=comparison,
        storage=_build_section(StorageConfig, raw.get("storage"), "storage"),
    )
    _validate(config)
    return config
