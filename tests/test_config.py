"""Tests for config.py: required options, typos, date formats and checks."""

import pytest
import yaml

from snap_stamps.config import ConfigError, load_config


@pytest.fixture
def config_file(tmp_path):
    """Write a minimal valid config into tmp_path and return a function that writes variants."""
    for name in ("bursts", "orbits"):
        (tmp_path / name).mkdir()
    (tmp_path / "dem.tif").write_text("")
    base = {
        "paths": {"burst_dir": str(tmp_path / "bursts"), "orbit_dir": str(tmp_path / "orbits"),
                  "dem_file": str(tmp_path / "dem.tif"), "dem_vertical_datum": "egm2008",
                  "work_dir": str(tmp_path / "run")},
        "aoi": {"bbox": [48.17, 48.22, 16.34, 16.37]},
        "stack": {"swaths": ["IW1"], "burst_ids": [154936, 154935], "start_date": 20200101,
                  "end_date": "2020-12-31"},
    }

    def write(**changes):
        content = {key: dict(value) for key, value in base.items()}
        for section, options in changes.items():
            content.setdefault(section, {}).update(options)
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(content))
        return path

    return write


def test_minimal_config_gets_defaults_and_normalized_values(config_file):
    config = load_config(config_file())
    assert config.stack.start_date == "20200101" and config.stack.end_date == "20201231"
    assert config.stack.burst_ids == [154935, 154936]  # sorted
    assert config.snap.esd and config.pystamps.kernels == "native"
    assert config.stamps_dir == config.paths.work_dir / "stamps"


def test_swaths_are_sorted(config_file):
    assert load_config(config_file(stack={"swaths": ["IW2", "IW1"]})).stack.swaths == ["IW1", "IW2"]


@pytest.mark.parametrize("swaths, message", [
    ("IW1", "must be a list"),
    ([], "must be a list"),
    (["IW4"], "not in"),
    (["IW1", "IW1"], "twice"),
    (["IW1", "IW3"], "neighbours"),
])
def test_invalid_swaths_are_rejected(config_file, swaths, message):
    with pytest.raises(ConfigError, match=message):
        load_config(config_file(stack={"swaths": swaths}))


def test_old_swath_option_gets_a_clear_message(config_file):
    with pytest.raises(ConfigError, match="stack.swaths"):
        load_config(config_file(stack={"swath": "IW1"}))


def test_storage_options_default_and_explicit(config_file):
    config = load_config(config_file())
    assert config.storage.max_run_gb is None and config.stamps.delete_images_after_prep is False
    config = load_config(config_file(storage={"max_run_gb": 85}, stamps={"delete_images_after_prep": True}))
    assert config.storage.max_run_gb == 85 and config.stamps.delete_images_after_prep is True
    with pytest.raises(ConfigError, match="max_run_gb"):
        load_config(config_file(storage={"max_run_gb": 0}))


def test_unknown_option_is_rejected(config_file):
    with pytest.raises(ConfigError, match="Unknown option"):
        load_config(config_file(snap={"paralel_pairs": 3}))


def test_unknown_stamps_parameter_is_rejected(config_file):
    with pytest.raises(ConfigError, match="StaMPS parameter"):
        load_config(config_file(stamps={"parameters": {"max_topo_error": 30}}))


def test_non_consecutive_bursts_are_rejected(config_file):
    with pytest.raises(ConfigError, match="consecutive"):
        load_config(config_file(stack={"burst_ids": [154935, 154937]}))


def test_single_burst_needs_esd_off(config_file):
    with pytest.raises(ConfigError, match="ESD"):
        load_config(config_file(stack={"burst_ids": [154935]}))
    assert load_config(config_file(stack={"burst_ids": [154935]}, snap={"esd": False})).snap.esd is False


def test_vertical_datum_is_checked(config_file):
    with pytest.raises(ConfigError, match="dem_vertical_datum"):
        load_config(config_file(paths={"dem_vertical_datum": "wgs84"}))


def test_invalid_date_is_rejected(config_file):
    with pytest.raises(ConfigError, match="not a valid date"):
        load_config(config_file(stack={"start_date": "2020-13-01"}))
    with pytest.raises(ConfigError, match="YYYYMMDD"):
        load_config(config_file(stack={"start_date": "January 2020"}))


@pytest.mark.parametrize("options", [{"memory_limit_gb": 0}, {"memory_limit_gb": -4}, {"cpu_workers": -1},
                                     {"parallel_patches": 0}, {"merge_parts": 0}])
def test_invalid_pystamps_resources_are_rejected(config_file, options):
    with pytest.raises(ConfigError):
        load_config(config_file(pystamps=options))


def test_pystamps_memory_limit_default_and_explicit(config_file):
    assert load_config(config_file()).pystamps.memory_limit_gb is None  # = 75 % of the RAM or container limit
    assert load_config(config_file(pystamps={"memory_limit_gb": 12})).pystamps.memory_limit_gb == 12


def test_merge_parts_default_is_one_dataset(config_file):
    assert load_config(config_file()).pystamps.merge_parts == 1
    assert load_config(config_file(pystamps={"merge_parts": 4})).pystamps.merge_parts == 4


def test_atmosphere_filter_is_on_by_default(config_file):
    assert load_config(config_file()).export.atmosphere_filter
    assert not load_config(config_file(export={"atmosphere_filter": False})).export.atmosphere_filter


@pytest.mark.parametrize("parameters", [{"scn_deramp_ifg": [3, 4]}, {"scn_kriging_flag": "y"},
                                        {"scn_wavelength": 0}])
def test_unsupported_atmosphere_filter_options_are_rejected(config_file, parameters):
    with pytest.raises(ConfigError, match="scn_"):
        load_config(config_file(stamps={"parameters": parameters}))
    # Without the filter the export does not use them.
    load_config(config_file(stamps={"parameters": parameters}, export={"atmosphere_filter": False}))
