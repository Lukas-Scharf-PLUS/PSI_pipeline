"""Tests for snap_orbits.py: linking orbit files into SNAP's folder layout."""

from snap_stamps.snap_orbits import link_orbit_files, orbit_month_folders

ORBIT = "S1B_OPER_AUX_POEORB_OPOD_20210318T182758_V20200131T225942_20200202T005942.EOF"


def test_orbit_month_folders_cover_start_and_stop_month():
    assert orbit_month_folders(ORBIT) == ("S1B", [("2020", "01"), ("2020", "02")])
    assert orbit_month_folders("S1B_OPER_AUX_RESORB_OPOD_x.EOF") is None


def test_link_orbit_files_only_links_needed_dates(tmp_path):
    orbits = tmp_path / "orbits"
    orbits.mkdir()
    (orbits / ORBIT).write_text("orbit")
    far_away = "S1A_OPER_AUX_POEORB_OPOD_20230101T000000_V20221201T225942_20221203T005942.EOF"
    (orbits / far_away).write_text("orbit")
    userdir = tmp_path / "snap_userdir"
    assert link_orbit_files(orbits, userdir, ["20200201"]) == 1
    base = userdir / "auxdata" / "Orbits" / "Sentinel-1" / "POEORB" / "S1B" / "2020"
    assert (base / "01" / ORBIT).is_symlink() and (base / "02" / ORBIT).read_text() == "orbit"
    # Running again must not fail on the existing links.
    assert link_orbit_files(orbits, userdir, ["20200201"]) == 1
