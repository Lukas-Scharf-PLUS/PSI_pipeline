"""Join the single-burst CDSE zips of one date into one multi-burst SAFE (phidown).

SNAP's TOPS processing (split, back-geocoding, ESD, deburst) expects a normal
Sentinel-1 SLC SAFE with several bursts per swath. ESD in particular needs two
neighbouring bursts in one product to measure the azimuth shift in their
overlap. phidown's ``merge_burst_safes`` builds such a SAFE from burst products.

Workaround for older data: phidown reads the ESA burst ID from the ``<burstId>``
element of each burst in the annotation XML. Products processed with the
Sentinel-1 IPF before version 3.40 (in our data: everything before about 2021)
do not have this element, and phidown stops with "Missing burstId". The burst ID
is known from the CDSE file name, so this module extracts the zips into a
temporary folder and adds the missing element there before merging. The
original zips are never changed.
"""

import logging
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from phidown.s1_burst_merge import merge_burst_safes

from .bursts import parse_burst_zip

logger = logging.getLogger(__name__)

BURST_TAG = "<burst>"
BURST_ID_TAG = "<burstId"


def add_missing_burst_id(annotation_file, burst_id):
    """Insert ``<burstId>`` into the (single) burst of an annotation XML if it is missing.

    Returns
    -------
    bool
        True if the file was changed, False if it already had a burst ID.

    Raises
    ------
    ValueError
        If the annotation has no ``<burst>`` element or more than one (not a burst product).
    """
    annotation_file = Path(annotation_file)
    text = annotation_file.read_text()
    if BURST_ID_TAG in text:
        return False
    burst_count = len(re.findall(re.escape(BURST_TAG), text))
    if burst_count != 1:
        raise ValueError(f"Expected one <burst> in {annotation_file.name}, found {burst_count}")
    text = text.replace(BURST_TAG, f"{BURST_TAG}\n        <burstId>{burst_id}</burstId>", 1)
    annotation_file.write_text(text)
    return True


def extract_burst_zip(zip_path, destination):
    """Extract one burst zip into ``destination`` and return the path of its SAFE folder.

    Raises
    ------
    ValueError
        If the zip does not contain exactly one top-level ``*.SAFE`` folder.
    """
    with zipfile.ZipFile(zip_path) as archive:
        top_level = {name.split("/")[0] for name in archive.namelist()}
        safe_names = [name for name in top_level if name.upper().endswith(".SAFE")]
        if len(safe_names) != 1:
            raise ValueError(f"{zip_path} does not contain exactly one SAFE folder: {sorted(top_level)}")
        # zipfile removes absolute paths and '..' from member names, so nothing lands outside destination.
        archive.extractall(destination)
    return Path(destination) / safe_names[0]


def assemble_safe(burst_zips, output_dir):
    """Merge the burst zips of one date into one SAFE in ``output_dir`` and return its path.

    Parameters
    ----------
    burst_zips : list[Path]
        CDSE burst zips of one date, consecutive burst IDs of one swath.
    output_dir : Path
        Folder for the merged SAFE (created if needed).

    Raises
    ------
    phidown.s1_burst_merge.BurstMergeError
        If phidown finds the bursts incompatible (different orbits, gaps in the IDs, ...).
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bursts-", dir=output_dir) as temporary:
        safes = []
        for index, zip_path in enumerate(burst_zips):
            burst = parse_burst_zip(zip_path)
            if burst is None:
                raise ValueError(f"Not a CDSE burst zip name: {zip_path}")
            safe = extract_burst_zip(zip_path, Path(temporary) / f"burst-{index}")
            for annotation in (safe / "annotation").glob("s1*.xml"):
                if add_missing_burst_id(annotation, burst.burst_id):
                    logger.debug("Added burstId %s to %s (old IPF product)", burst.burst_id, annotation.name)
            safes.append(safe)
        merged = merge_burst_safes(safes, output_dir, overwrite=True)
    logger.info("Assembled %s from %d bursts", Path(merged).name, len(burst_zips))
    return Path(merged)


def remove_safe(safe_path):
    """Delete an assembled SAFE folder (it is rebuilt from the zips when needed again)."""
    shutil.rmtree(safe_path, ignore_errors=True)
