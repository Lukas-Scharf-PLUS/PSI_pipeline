"""Download step: fetch missing bursts from CDSE with phidown (optional).

Searches the CDSE burst catalogue for the configured bursts (burst IDs, swaths,
polarization, relative orbit, period) and downloads every burst that has no
local zip yet, with CDSE's "burst on demand" service. Downloads go to
``<burst_dir>/t<orbit>_<burst id>_<swath>/``, the layout already used for the
Vienna data, and get CDSE's file names, so ``bursts.py`` finds them.

Off by default (``download.enabled``). Needs a CDSE account in the environment
variables ``CDSE_USERNAME`` and ``CDSE_PASSWORD`` (never in the config file).
"""

import logging
import os
from pathlib import Path

from .bursts import find_burst_zips

logger = logging.getLogger(__name__)

USERNAME_VARIABLE = "CDSE_USERNAME"
PASSWORD_VARIABLE = "CDSE_PASSWORD"
MAX_SEARCH_RESULTS = 1000  # per burst; 6-day revisit over 10 years is about 600


def _iso(date):
    """'YYYYMMDD' -> 'YYYY-MM-DDT00:00:00' for the catalogue search."""
    return f"{date[:4]}-{date[4:6]}-{date[6:]}T00:00:00"


def _end_of_day(date):
    """'YYYYMMDD' -> 'YYYY-MM-DDT23:59:59' (the end date is inclusive)."""
    return f"{date[:4]}-{date[4:6]}-{date[6:]}T23:59:59"


def search_bursts(stack_config, swath, burst_id):
    """Return the CDSE catalogue entries (pandas DataFrame) of one burst over the configured period."""
    from phidown.search import CopernicusDataSearcher

    searcher = CopernicusDataSearcher()
    searcher.query_by_filter(
        burst_mode=True,
        burst_id=burst_id,
        swath_identifier=swath,
        polarisation_channels=stack_config.polarization,
        relative_orbit_number=stack_config.relative_orbit,
        start_date=_iso(stack_config.start_date),
        end_date=_end_of_day(stack_config.end_date),
        top=MAX_SEARCH_RESULTS,
    )
    return searcher.execute_query()


def missing_bursts(config):
    """Return [(catalogue id, swath, burst id, date)] of bursts in the catalogue without a local zip."""
    stack_config = config.stack
    local = {(burst.swath, burst.burst_id, burst.date) for burst in find_burst_zips(
        config.paths.burst_dir, stack_config.swaths, stack_config.polarization, stack_config.burst_ids)}
    missing = []
    for swath in stack_config.swaths:
        for burst_id in stack_config.burst_ids:
            results = search_bursts(stack_config, swath, burst_id)
            for _, row in results.iterrows():
                date = str(row["ContentDate"]["Start"])[:10].replace("-", "")
                if (swath, burst_id, date) not in local and date not in stack_config.exclude_dates:
                    missing.append((row["Id"], swath, burst_id, date))
            logger.info("Burst %s %s: %d in the catalogue", swath, burst_id, len(results))
    return missing


def run_download(config):
    """Pipeline step 'download': download missing bursts (only if ``download.enabled``).

    Raises
    ------
    ValueError
        If downloads are enabled but the relative orbit or the CDSE credentials are missing.
    """
    if not config.download.enabled:
        logger.info("Download disabled (download.enabled: false): using the local burst zips only")
        return
    if config.stack.relative_orbit is None:
        raise ValueError("stack.relative_orbit is needed to search the CDSE burst catalogue")
    username, password = os.environ.get(USERNAME_VARIABLE), os.environ.get(PASSWORD_VARIABLE)
    if not username or not password:
        raise ValueError(f"Set {USERNAME_VARIABLE} and {PASSWORD_VARIABLE} to download from CDSE")

    from phidown.downloader import TokenManager, download_burst_on_demand

    missing = missing_bursts(config)
    logger.info("%d burst(s) to download", len(missing))
    if not missing:
        return
    token = TokenManager(username, password)  # refreshes the token during long downloads
    for number, (catalogue_id, swath, burst_id, date) in enumerate(missing, start=1):
        folder = Path(config.paths.burst_dir) / f"t{config.stack.relative_orbit:03d}_{burst_id}_{swath.lower()}"
        logger.info("[%d/%d] downloading burst %s %s of %s", number, len(missing), swath, burst_id, date)
        download_burst_on_demand(catalogue_id, token, folder, retry_count=3)
