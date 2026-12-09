"""Tests for safe_assembly.py: burstId workaround and (with real data) the phidown merge."""

from pathlib import Path

import pytest

from snap_stamps.safe_assembly import add_missing_burst_id, assemble_safe

OLD_ANNOTATION = "<product><swathTiming><burstList count=\"1\"><burst>\n<azimuthTime>t</azimuthTime>\n</burst></burstList></swathTiming></product>"
REAL_BURSTS = Path("/home/lukas/projects/ADUCAT/my_repos/InSAR_pipeline_new/data/bursts")
REAL_ZIPS = [REAL_BURSTS / "t073_154935_iw1" / "S1A_SLC_20200106T164220_154935_IW1_VV_152540.zip",
             REAL_BURSTS / "t073_154936_iw1" / "S1A_SLC_20200106T164222_154936_IW1_VV_152540.zip"]


def test_add_missing_burst_id_inserts_once(tmp_path):
    annotation = tmp_path / "s1b-iw1-slc-vv.xml"
    annotation.write_text(OLD_ANNOTATION)
    assert add_missing_burst_id(annotation, 154935) is True
    assert "<burst>\n        <burstId>154935</burstId>" in annotation.read_text()
    assert add_missing_burst_id(annotation, 154935) is False  # already there


def test_add_missing_burst_id_refuses_multi_burst_annotation(tmp_path):
    annotation = tmp_path / "s1a-iw1-slc-vv.xml"
    annotation.write_text("<burst></burst><burst></burst>")
    with pytest.raises(ValueError):
        add_missing_burst_id(annotation, 1)


@pytest.mark.skipif(not all(path.exists() for path in REAL_ZIPS), reason="Vienna burst data not available")
def test_assemble_two_real_bursts_of_2020(tmp_path):
    """2020 bursts (IPF 3.10) lack <burstId>: the merge only works with the workaround."""
    safe = assemble_safe(REAL_ZIPS, tmp_path)
    assert safe.name.startswith("S1B_IW_SLC__1SSV_20200106T164219")
    annotation = next((safe / "annotation").glob("s1b-iw1-slc-vv-*.xml")).read_text()
    assert annotation.count("<burst>") == 2
    assert [item for item in tmp_path.iterdir() if item.name.startswith("bursts-")] == []  # temp removed
