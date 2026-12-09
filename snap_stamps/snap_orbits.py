"""Make local precise orbit files visible to SNAP's Apply-Orbit-File.

SNAP's "Sentinel Precise (Auto Download)" first looks for orbit files in its
auxdata folder and downloads only what is missing there:

    <snap userdir>/auxdata/Orbits/Sentinel-1/POEORB/<S1A|S1B|...>/<YYYY>/<MM>/*.EOF

The pipeline runs SNAP with its own user folder inside the run folder (so runs
do not depend on ~/.snap and do not write there) and links the already
downloaded orbit files into that layout. No orbit is downloaded during a run.
"""

import datetime
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

ORBIT_FILE_PATTERN = re.compile(
    r"^(?P<mission>S1[A-D])_OPER_AUX_POEORB_OPOD_\d{8}T\d{6}_V(?P<start>\d{8})T\d{6}_(?P<stop>\d{8})T\d{6}\.EOF$"
)
ORBIT_SUBFOLDER = Path("auxdata") / "Orbits" / "Sentinel-1" / "POEORB"
# An orbit file covers about 26 h around its day; one extra day on each side is enough.
DATE_MARGIN_DAYS = 2


def orbit_month_folders(file_name):
    """Return (mission, [(YYYY, MM), ...]) for the months an orbit file's validity touches.

    Returns None if the name is not a precise orbit (POEORB) file name.
    """
    match = ORBIT_FILE_PATTERN.match(file_name)
    if match is None:
        return None
    months = []
    for key in ("start", "stop"):
        value = match[key]
        month = (value[:4], value[4:6])
        if month not in months:
            months.append(month)
    return match["mission"], months


def link_orbit_files(orbit_dir, snap_userdir, dates):
    """Link the orbit files needed for ``dates`` into SNAP's auxdata layout.

    Parameters
    ----------
    orbit_dir : Path
        Folder with ``*.EOF`` precise orbit files (searched recursively).
    snap_userdir : Path
        SNAP user folder of this run.
    dates : list[str]
        Acquisition dates 'YYYYMMDD' of the stack.

    Returns
    -------
    int
        Number of orbit files linked.
    """
    first = datetime.datetime.strptime(min(dates), "%Y%m%d") - datetime.timedelta(days=DATE_MARGIN_DAYS)
    last = datetime.datetime.strptime(max(dates), "%Y%m%d") + datetime.timedelta(days=DATE_MARGIN_DAYS)
    target_root = Path(snap_userdir) / ORBIT_SUBFOLDER
    linked = 0
    for orbit_file in sorted(Path(orbit_dir).rglob("*.EOF")):
        match = ORBIT_FILE_PATTERN.match(orbit_file.name)
        if match is None:
            continue
        start = datetime.datetime.strptime(match["start"], "%Y%m%d")
        if not first <= start <= last:
            continue
        mission, months = orbit_month_folders(orbit_file.name)
        # Linked into the folder of every month its validity touches, so SNAP finds
        # it for acquisitions on the first/last day of a month as well.
        for year, month in months:
            target = target_root / mission / year / month / orbit_file.name
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.is_symlink() and not target.exists():
                target.symlink_to(orbit_file.resolve())
        linked += 1
    logger.info("Linked %d orbit files into %s", linked, target_root)
    return linked
