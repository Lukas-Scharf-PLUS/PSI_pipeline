"""Tests for bursts.py: file name parsing, complete dates and the reference date."""

from pathlib import Path

import pytest

from snap_stamps.bursts import choose_reference_date, group_complete_dates, parse_burst_zip

NAME = "S1A_SLC_20200106T164220_154935_IW1_VV_152540.zip"


def test_parse_burst_zip_reads_date_burst_swath_polarization():
    burst = parse_burst_zip(Path("/data") / NAME)
    assert (burst.date, burst.burst_id, burst.swath, burst.polarization) == ("20200106", 154935, "IW1", "VV")


def test_parse_burst_zip_ignores_other_files():
    assert parse_burst_zip("S1A_IW_SLC__1SDV_20200106T164212_20200106T164239.zip") is None


def _bursts(*items, swath="IW1"):
    return [parse_burst_zip(f"S1A_SLC_{date}T164220_{burst_id}_{swath}_VV_1.zip") for date, burst_id in items]


def test_group_complete_dates_skips_incomplete_and_excluded_dates():
    bursts = _bursts(("20200106", 1), ("20200106", 2), ("20200112", 1), ("20200118", 1), ("20200118", 2))
    complete, incomplete = group_complete_dates(bursts, ["IW1"], [1, 2], "20200101", "20201231", {"20200118"})
    assert list(complete) == ["20200106"]
    assert [path.name for path in complete["20200106"]["IW1"]][0].endswith("_1_IW1_VV_1.zip")
    assert incomplete == {"20200112": ["IW1 2"]}


def test_group_complete_dates_respects_period():
    bursts = _bursts(("20191231", 1), ("20200106", 1))
    complete, _ = group_complete_dates(bursts, ["IW1"], [1], "20200101", "20200131")
    assert list(complete) == ["20200106"]


def test_group_complete_dates_needs_every_burst_in_every_swath():
    bursts = (_bursts(("20200106", 1), ("20200106", 2), ("20200112", 1), ("20200112", 2))
              + _bursts(("20200106", 2), ("20200106", 1), ("20200112", 1), swath="IW2"))
    complete, incomplete = group_complete_dates(bursts, ["IW1", "IW2"], [1, 2], "20200101", "20201231")
    assert list(complete) == ["20200106"]
    assert {swath: [path.name.split("_")[3] for path in paths]
            for swath, paths in complete["20200106"].items()} == {"IW1": ["1", "2"], "IW2": ["1", "2"]}
    assert incomplete == {"20200112": ["IW2 2"]}


def test_group_complete_dates_ignores_swaths_that_are_not_configured():
    bursts = _bursts(("20200106", 1)) + _bursts(("20200106", 1), swath="IW3")
    complete, _ = group_complete_dates(bursts, ["IW1"], [1], "20200101", "20201231")
    assert list(complete["20200106"]) == ["IW1"]


def test_choose_reference_date_takes_middle_of_period():
    # Middle of 2020-01-01 .. 2020-12-31 is 2020-07-01: 2020-03-01 is closer to it than 2020-12-31.
    assert choose_reference_date(["20200101", "20200110", "20200301", "20201231"]) == "20200301"
    assert choose_reference_date(["20200101", "20200601", "20200620", "20201231"]) == "20200620"


def test_choose_reference_date_checks_requested_date():
    assert choose_reference_date(["20200101", "20200107"], "20200107") == "20200107"
    with pytest.raises(ValueError):
        choose_reference_date(["20200101"], "20200107")
