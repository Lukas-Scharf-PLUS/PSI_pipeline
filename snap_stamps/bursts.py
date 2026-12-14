"""Find the CDSE burst zips that form the stack and choose the reference date.

CDSE "burst on demand" products are zips with one single-burst SAFE each, named
like ``S1A_SLC_20200106T164220_154935_IW1_VV_152540.zip``:
acquisition time, ESA burst ID, swath, polarization, a product number.

Note: the platform prefix in these file names is not reliable. The CDSE catalogue's
burst ``Name`` always starts with ``S1A`` (also for S1B, S1C and S1D bursts), and
downloaders that name the zip after it, like InSAR_pipeline_new, inherit that. So
only date, burst ID, swath and polarization are taken from the name. The platform
comes from the SAFE itself later.

A date is used only if *all* configured bursts exist for it, in every configured
swath, because SNAP's ESD needs the burst overlap and every date must cover the
same area.
"""

import csv
import datetime
import logging
import re
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

BURST_ZIP_PATTERN = re.compile(
    r"_SLC_(?P<date>\d{8})T(?P<time>\d{6})_(?P<burst_id>\d+)_(?P<swath>IW[1-3])"
    r"_(?P<polarization>[VH]{2})_.*\.zip$"
)
STACK_TABLE_NAME = "stack.csv"


@dataclass(frozen=True)
class BurstZip:
    """One CDSE burst zip and what its file name says."""

    path: Path
    date: str          # YYYYMMDD (UTC)
    burst_id: int
    swath: str         # IW1, IW2, IW3
    polarization: str  # VV, VH, ...


@dataclass
class BurstStack:
    """The dates of the stack and the burst zips of each date.

    ``zips_by_date`` maps 'YYYYMMDD' to ``{swath: [zip paths sorted by burst ID]}``.
    """

    reference_date: str
    zips_by_date: dict

    @property
    def dates(self):
        """All dates of the stack, sorted."""
        return sorted(self.zips_by_date)

    @property
    def secondary_dates(self):
        """All dates except the reference date, sorted."""
        return [date for date in self.dates if date != self.reference_date]


def parse_burst_zip(path):
    """Return a ``BurstZip`` for a CDSE burst zip file name, or None if the name does not match."""
    match = BURST_ZIP_PATTERN.search(Path(path).name)
    if match is None:
        return None
    return BurstZip(
        path=Path(path),
        date=match["date"],
        burst_id=int(match["burst_id"]),
        swath=match["swath"],
        polarization=match["polarization"],
    )


def find_burst_zips(burst_dir, swaths, polarization, burst_ids):
    """Return all burst zips below ``burst_dir`` for the given swaths, polarization and burst IDs."""
    wanted_ids, wanted_swaths = set(burst_ids), set(swaths)
    found = []
    for path in sorted(Path(burst_dir).rglob("*.zip")):
        burst = parse_burst_zip(path)
        if (burst and burst.swath in wanted_swaths and burst.polarization == polarization
                and burst.burst_id in wanted_ids):
            found.append(burst)
    return found


def group_complete_dates(bursts, swaths, burst_ids, start_date, end_date, exclude_dates=()):
    """Group burst zips by date and keep only dates that have every burst in every swath.

    Returns
    -------
    tuple[dict, dict]
        ``complete``: date -> {swath: list of zip paths (sorted by burst ID)};
        ``incomplete``: date -> list of missing bursts like 'IW2 154936' (for the log).
    """
    by_date = {}
    for burst in bursts:
        if not start_date <= burst.date <= end_date or burst.date in exclude_dates:
            continue
        per_burst = by_date.setdefault(burst.date, {})
        key = (burst.swath, burst.burst_id)
        if key in per_burst:
            # Two zips of the same burst and date: keep the first (sorted by name), but say so.
            logger.warning("Duplicate burst %s %s on %s: using %s, ignoring %s", burst.swath, burst.burst_id,
                           burst.date, per_burst[key].name, burst.path.name)
            continue
        per_burst[key] = burst.path

    complete, incomplete = {}, {}
    for date, per_burst in sorted(by_date.items()):
        missing = [f"{swath} {burst_id}" for swath in swaths for burst_id in burst_ids
                   if (swath, burst_id) not in per_burst]
        if missing:
            incomplete[date] = missing
        else:
            complete[date] = {swath: [per_burst[(swath, burst_id)] for burst_id in burst_ids] for swath in swaths}
    return complete, incomplete


def choose_reference_date(dates, requested=None):
    """Return the reference (StaMPS 'master') date.

    StaMPS PS processing uses one reference for all interferograms. Without a
    requested date, the date closest to the middle of the time span is used: it
    keeps the longest temporal baselines (and so the temporal decorrelation) as
    short as possible. A requested date must be one of the stack dates.

    Raises
    ------
    ValueError
        If there are no dates, or the requested date is not in the stack.
    """
    dates = sorted(dates)
    if not dates:
        raise ValueError("No dates in the stack")
    if requested is not None:
        if requested not in dates:
            raise ValueError(f"Reference date {requested} is not a complete date of the stack")
        return requested
    as_days = [datetime.datetime.strptime(date, "%Y%m%d").toordinal() for date in dates]
    middle = (as_days[0] + as_days[-1]) / 2
    return min(dates, key=lambda date: abs(datetime.datetime.strptime(date, "%Y%m%d").toordinal() - middle))


def build_stack(config):
    """Build the burst stack from the local burst zips, as configured in ``config.stack``.

    Raises
    ------
    ValueError
        If no complete date is found or the reference date is not usable.
    """
    stack_config = config.stack
    bursts = find_burst_zips(config.paths.burst_dir, stack_config.swaths, stack_config.polarization,
                             stack_config.burst_ids)
    complete, incomplete = group_complete_dates(bursts, stack_config.swaths, stack_config.burst_ids,
                                                stack_config.start_date, stack_config.end_date,
                                                set(stack_config.exclude_dates))
    for date, missing in incomplete.items():
        logger.warning("Skipping %s: burst(s) %s missing", date, missing)
    if not complete:
        raise ValueError(
            f"No date with all bursts {stack_config.burst_ids} in {stack_config.swaths} ({stack_config.polarization}) "
            f"between {stack_config.start_date} and {stack_config.end_date} in {config.paths.burst_dir}"
        )
    reference = choose_reference_date(complete, stack_config.reference_date)
    logger.info("Stack: %d dates (%s - %s), reference %s, %d incomplete dates skipped",
                len(complete), min(complete), max(complete), reference, len(incomplete))
    return BurstStack(reference_date=reference, zips_by_date=complete)


def write_stack_table(stack, path):
    """Write the stack as CSV (date, role, burst zips) for the record and return its path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "role", "burst_zips"])
        for date in stack.dates:
            role = "reference" if date == stack.reference_date else "secondary"
            zips = [zip_path for paths in stack.zips_by_date[date].values() for zip_path in paths]
            writer.writerow([date, role, ";".join(str(zip_path) for zip_path in zips)])
    return path
