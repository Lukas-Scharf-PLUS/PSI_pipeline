"""Tests for stamps_parameters.py: parms.mat must be read by pystamps as StaMPS values."""

import math

import pytest

from snap_stamps.stamps_parameters import build_parameters, geometry_from_rslc_par, write_parms_mat

RSLC_PAR = """title: S1B
radar_frequency:   5.405000454334350e+09
heading:   -13.1234
range_samples:  740
"""


def test_geometry_from_rslc_par(tmp_path):
    par = tmp_path / "20200118.rslc.par"
    par.write_text(RSLC_PAR)
    wavelength, heading = geometry_from_rslc_par(par)
    assert wavelength == pytest.approx(0.05546576, abs=1e-7)
    assert heading == pytest.approx(-13.1234)


def test_overrides_and_unknown_names():
    parameters = build_parameters({"max_topo_err": 30}, 0.0555, -13.0)
    assert parameters["max_topo_err"] == 30 and parameters["select_method"] == "DENSITY"
    with pytest.raises(ValueError):
        build_parameters({"max_topo_error": 30}, 0.0555, -13.0)


def test_pystamps_reads_the_written_parms(tmp_path):
    pytest.importorskip("pystamps")
    from pystamps.io.mat import read_mat
    from pystamps.pipeline.ported import _load_parms  # how pystamps itself reads them

    write_parms_mat(tmp_path, build_parameters({}, 0.0555, -13.0))
    raw = read_mat(tmp_path / "parms.mat")
    assert raw["unwrap_method"] == "3D" and raw["lambda"] == pytest.approx(0.0555)
    assert math.isinf(raw["weed_max_noise"])
    parms = _load_parms(tmp_path)
    # pystamps' own fallbacks are PERCENT / 'y' / 360: these must be StaMPS' values instead.
    assert parms.select_method == "DENSITY"
    assert parms.weed_neighbours == "n"
    assert parms.weed_time_win == 730
    assert parms.drop_ifg_index.size == 0
