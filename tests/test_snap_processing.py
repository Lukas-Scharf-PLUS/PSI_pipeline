"""Tests for the SNAP graph written by snap_processing.py (no SNAP needed)."""

import xml.etree.ElementTree as ElementTree

from snap_stamps.snap_processing import split_orbit_graph


def test_split_orbit_graph_enables_single_swath_mode():
    """The phidown SAFE has one swath only, so Split must run in single-swath mode."""
    xml = split_orbit_graph("/data/a&b/S1.SAFE", "/out/20200118_orb.dim", "IW1", "VV")
    graph = ElementTree.fromstring(xml)  # also checks that the '&' in the path is escaped

    nodes = {node.get("id"): node for node in graph.iter("node")}
    assert [node.findtext("operator") for node in nodes.values()] == [
        "Read", "TOPSAR-Split", "Apply-Orbit-File", "Write"]
    split = nodes["Split"].find("parameters")
    assert split.findtext("enableSingleSwathMode") == "true"
    assert split.findtext("subswath") == "IW1"
    assert split.findtext("selectedPolarisations") == "VV"
    assert nodes["Read"].findtext("parameters/file") == "/data/a&b/S1.SAFE"
    assert nodes["Write"].findtext("parameters/file") == "/out/20200118_orb.dim"
    assert nodes["Orbit"].find("sources/sourceProduct").get("refid") == "Split"
