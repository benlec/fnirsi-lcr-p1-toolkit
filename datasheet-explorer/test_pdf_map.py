"""Tests for pdf_map.py (PDF maps: reading notes tied to one PDF by SHA-256).

Run from datasheet-explorer/:
    uv run --no-project --with pytest --with pymupdf pytest test_pdf_map.py -v
The real-PDF tests need a vector datasheet with at least one figure that has curves:
    $env:DATASHEET_TEST_PDF = "<abs path>\\datasheets\\MPF4393.pdf"
"""
import copy
import json
import os
import shutil

import pytest

import pdf_map

PDF = os.environ.get("DATASHEET_TEST_PDF", "")
needs_pdf = pytest.mark.skipif(not os.path.isfile(PDF), reason="set DATASHEET_TEST_PDF to a real datasheet PDF")

VALID = {
    "schema": 1,
    "pdf": {"file": "X.pdf", "sha256": "0" * 64, "get_it": {"url": "https://example.invalid/x.pdf"}},
    "explored": "2026-11-29",
    "figures": [{"number": 3, "caption": "Figure 3. Something", "has_curves": True, "curve_count": 2,
                 "x_axis": {"quantity": "Ic", "unit": "mA", "kind": "log"},
                 "curves": [{"order": 1, "meaning": "25 °C"}, {"order": 2, "meaning": "-55 °C"}]}],
}


def test_validate_accepts_a_reading_map():
    assert pdf_map.validate(VALID) == []


@pytest.mark.parametrize("where,key,val", [
    ("figure", "min", 450), ("figure", "typ", 1.0), ("figure", "points", [[1, 2]]),
    ("curve", "value_at_2mA", 2.16), ("top", "verdict", "consistent"), ("axis", "max", 1000),
])
def test_validate_rejects_any_spec_or_reading(where, key, val):
    m = copy.deepcopy(VALID)
    target = {"figure": m["figures"][0], "curve": m["figures"][0]["curves"][0], "top": m,
              "axis": m["figures"][0]["x_axis"]}[where]
    target[key] = val
    errs = pdf_map.validate(m)
    assert errs and key in errs[0]


def test_validate_requires_caption_sha_and_curve_count():
    m = copy.deepcopy(VALID)
    del m["figures"][0]["caption"]
    del m["figures"][0]["curve_count"]
    m["pdf"]["sha256"] = "ABC"
    errs = " | ".join(pdf_map.validate(m))
    assert "caption" in errs and "curve_count" in errs and "sha256" in errs


def _map_for(pdf):
    """Build a minimal map from the PDF itself: its first figure that has curves."""
    import datasheet_pdf as dpdf
    for f in dpdf.list_figures(pdf):
        r = dpdf.extract_curve(pdf, f["number"])
        if r.get("found") and r.get("curves"):
            return {"schema": 1, "pdf": {"file": os.path.basename(pdf), "sha256": pdf_map.sha256(pdf)},
                    "explored": "test", "figures": [{"number": f["number"], "caption": f["title"],
                                                     "has_curves": True, "curve_count": len(r["curves"])}]}
    pytest.skip("no figure with curves in DATASHEET_TEST_PDF")


@needs_pdf
def test_check_exact_compatible_and_rejected(tmp_path):
    m = _map_for(PDF)
    mp = tmp_path / "m.map.json"
    mp.write_text(json.dumps(m), encoding="utf-8")
    assert pdf_map.check(PDF, mp) == {"ok": True, "match": "exact", "map": str(mp), "problems": []}

    other = tmp_path / "other.pdf"                       # same content, different bytes
    other.write_bytes(open(PDF, "rb").read() + b"\n")
    assert pdf_map.check(other, mp)["match"] == "compatible"

    bad = copy.deepcopy(m)
    bad["figures"][0]["curve_count"] += 1
    mp.write_text(json.dumps(bad), encoding="utf-8")
    r = pdf_map.check(PDF, mp)
    assert not r["ok"] and "curves" in r["problems"][0]

    bad = copy.deepcopy(m)
    bad["figures"][0]["caption"] = "Figure 1. Not this one"
    mp.write_text(json.dumps(bad), encoding="utf-8")
    r = pdf_map.check(PDF, mp)
    assert not r["ok"] and "caption" in r["problems"][0]


@needs_pdf
def test_find_map_by_stem_then_by_sha(tmp_path, monkeypatch):
    m = _map_for(PDF)
    pdf = tmp_path / "part.pdf"
    shutil.copy(PDF, pdf)
    shared = tmp_path / "shared"
    shared.mkdir()
    monkeypatch.setattr(pdf_map, "SHARED_DIR", shared)
    assert pdf_map.find_map(pdf) is None
    (shared / "some-other-name.map.json").write_text(json.dumps(m), encoding="utf-8")
    assert pdf_map.find_map(pdf) == shared / "some-other-name.map.json"   # found by SHA-256
    local = tmp_path / "part.map.json"
    local.write_text(json.dumps(m), encoding="utf-8")
    assert pdf_map.find_map(pdf) == local                                 # local wins


@needs_pdf
def test_find_map_by_part_for_a_mirror_copy(tmp_path, monkeypatch):
    # A mirror's copy of the datasheet has another hash; the map is found by the part named in
    # the file name, and check() reports it compatible (same captions and curve counts).
    m = _map_for(PDF)
    m["pdf"]["parts"] = ["XPART1", "XPART2"]
    monkeypatch.setattr(pdf_map, "SHARED_DIR", tmp_path / "none")
    (tmp_path / "vendor-name.map.json").write_text(json.dumps(m), encoding="utf-8")
    mirror = tmp_path / "XPART1.pdf"
    mirror.write_bytes(open(PDF, "rb").read() + b"\n")
    assert pdf_map.find_map(mirror) == tmp_path / "vendor-name.map.json"
    assert pdf_map.check(mirror)["match"] == "compatible"
