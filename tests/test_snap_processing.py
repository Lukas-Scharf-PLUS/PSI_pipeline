"""Tests for the SNAP graphs and helpers of snap_processing.py (no SNAP needed)."""

import xml.etree.ElementTree as ElementTree
from pathlib import Path
from types import SimpleNamespace

import pytest

from snap_stamps import snap_processing
from snap_stamps.snap_processing import delete_products, split_orbit_graph


def test_split_orbit_graph_enables_single_swath_mode():
    """With one configured swath the phidown SAFE has only that swath, so Split must run in single-swath mode."""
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


class _FakeGpt:
    """Records the sarpyx calls instead of running SNAP."""

    def __init__(self, calls):
        self.calls = calls

    def topsar_merge_products(self, **arguments):
        self.calls.append(arguments)
        return "/w/merged.dim"


def test_join_swaths_merges_several_swaths_with_sarpyx(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(snap_processing, "_gpt", lambda product, outdir, settings: _FakeGpt(calls))
    settings = SimpleNamespace(polarization="VV", keep_intermediate=True)
    merged = snap_processing.join_swaths(["/w/a_IW1_deb.dim", "/w/a_IW2_deb.dim"], tmp_path, "a_deb", settings)
    assert str(merged) == "/w/merged.dim"
    assert calls == [{"source_products": [Path("/w/a_IW1_deb.dim"), Path("/w/a_IW2_deb.dim")],
                      "selected_polarisations": ["VV"], "output_name": "a_deb"}]


def test_join_swaths_passes_a_single_swath_through(tmp_path, monkeypatch):
    monkeypatch.setattr(snap_processing, "_gpt", lambda *arguments: pytest.fail("no merge for one swath"))
    assert snap_processing.join_swaths(["/w/a_IW1_deb.dim"], tmp_path, "a_deb", SimpleNamespace()) == "/w/a_IW1_deb.dim"


def _product(folder, name):
    (folder / f"{name}.data").mkdir()
    (folder / f"{name}.data" / "band.img").write_bytes(b"1234")
    (folder / f"{name}.dim").write_text("<Dimap_Document/>")
    return folder / f"{name}.dim"


def test_delete_products_removes_dim_and_data(tmp_path):
    first, second = _product(tmp_path, "first"), _product(tmp_path, "second")
    delete_products(SimpleNamespace(keep_intermediate=False), first, second)
    assert list(tmp_path.iterdir()) == []


def test_delete_products_keeps_everything_with_keep_intermediate(tmp_path):
    product = _product(tmp_path, "first")
    delete_products(SimpleNamespace(keep_intermediate=True), product)
    assert product.exists() and product.with_suffix(".data").exists()
