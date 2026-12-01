"""PDF maps: reading notes for a datasheet PDF, so a later check does not re-explore it.

A map records HOW to read a PDF's figures (which figure, what each curve is, which axis, the
scale factor), never WHAT the part should measure. It is not a conformance profile: no min/typ/max,
no value read off a curve, no verdict. `validate` enforces that with an allowlist of keys.

A map is tied to one PDF by its SHA-256. `check` re-verifies it against the PDF on every use:
  - same SHA-256  -> "exact" (captions and curve counts are still re-checked, it is cheap);
  - other SHA-256 -> "compatible" only if every mapped figure has the same caption at the same
    number and the same curve count; otherwise the map is rejected and the PDF must be re-explored.

Maps live in two places, read in this order:
  - next to the PDF:  datasheets/<pdf stem>.map.json   (local, git-ignored, written by the agent)
  - shared:           pdf-maps/<pdf stem>.map.json     (tracked, curated by the user)

CLI (from the repo root):
    uv run --no-project --with pymupdf python datasheet-explorer/pdf_map.py check <pdf> [--map <path>]
    uv run --no-project --with pymupdf python datasheet-explorer/pdf_map.py validate <map>
Prints JSON. Exit code 0 = usable map, 1 = no map / rejected / invalid.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Optional

SCHEMA = 1
REPO = Path(__file__).resolve().parent.parent
SHARED_DIR = REPO / "pdf-maps"

# Allowed keys per level. Anything else (min, typ, max, points, hfe, verdict, ...) is rejected.
TOP_KEYS = {"schema", "pdf", "explored", "explored_by", "figures", "skip"}
PDF_KEYS = {"file", "sha256", "bytes", "pages", "manufacturer", "parts", "get_it"}
GET_IT_KEYS = {"datasheets_md_uuid", "url"}
FIGURE_KEYS = {"number", "caption", "page", "use", "has_curves", "curve_count", "x_axis",
               "y_axis", "y2_axis", "curves", "conditions", "note"}
AXIS_KEYS = {"quantity", "unit", "kind", "side", "normalized", "to_left_scale"}
CURVE_KEYS = {"order", "meaning", "axis", "y_scale"}
SKIP_KEYS = {"numbers", "why"}


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm(caption: str) -> str:
    """Compare captions loosely: the PDF uses U+2212 minus signs and varying spaces."""
    return " ".join(str(caption).replace("\u2212", "-").split()).lower()


def validate(m: dict) -> list[str]:
    """Return the list of problems in a map (empty = valid)."""
    errs = []

    def keys(obj, allowed, where):
        if not isinstance(obj, dict):
            errs.append(f"{where}: must be an object")
            return False
        extra = set(obj) - allowed
        if extra:
            errs.append(f"{where}: keys not allowed in a map {sorted(extra)} "
                        "(a map stores how to read the PDF, never spec values or curve readings)")
        return True

    if not keys(m, TOP_KEYS, "map"):
        return errs
    if m.get("schema") != SCHEMA:
        errs.append(f"schema must be {SCHEMA}")
    if keys(m.get("pdf"), PDF_KEYS, "pdf"):
        sha = m["pdf"].get("sha256", "")
        if not (isinstance(sha, str) and len(sha) == 64 and all(c in "0123456789abcdef" for c in sha)):
            errs.append("pdf.sha256 must be a lowercase 64-hex SHA-256")
        if "get_it" in m["pdf"]:
            keys(m["pdf"]["get_it"], GET_IT_KEYS, "pdf.get_it")
    figs = m.get("figures")
    if not isinstance(figs, list) or not figs:
        errs.append("figures must be a non-empty list")
        figs = []
    for i, f in enumerate(figs):
        w = f"figures[{i}]"
        if not keys(f, FIGURE_KEYS, w):
            continue
        if not isinstance(f.get("number"), int):
            errs.append(f"{w}.number must be an integer")
        if not f.get("caption"):
            errs.append(f"{w}.caption is required (it is how the map is checked against the PDF)")
        if f.get("has_curves") and not isinstance(f.get("curve_count"), int):
            errs.append(f"{w}.curve_count is required when has_curves is true")
        for ax in ("x_axis", "y_axis", "y2_axis"):
            if ax in f:
                keys(f[ax], AXIS_KEYS, f"{w}.{ax}")
        for j, c in enumerate(f.get("curves", [])):
            keys(c, CURVE_KEYS, f"{w}.curves[{j}]")
    for i, s in enumerate(m.get("skip", [])):
        keys(s, SKIP_KEYS, f"skip[{i}]")
    return errs


def find_map(pdf_path) -> Optional[Path]:
    """Local map next to the PDF first, then the shared folder; by stem, then by SHA-256."""
    pdf = Path(pdf_path)
    dirs = [pdf.parent, SHARED_DIR]
    for d in dirs:
        p = d / f"{pdf.stem}.map.json"
        if p.is_file():
            return p
    digest = sha256(pdf)
    maps = []
    for d in dirs:
        for p in sorted(d.glob("*.map.json")) if d.is_dir() else []:
            try:
                maps.append((p, json.loads(p.read_text(encoding="utf-8"))))
            except (ValueError, OSError):
                continue
    for p, m in maps:
        if (m.get("pdf") or {}).get("sha256") == digest:
            return p
    # Another copy of the same datasheet (a mirror re-saves the file, so the hash differs):
    # a map that lists the part named by the PDF file ("MPSA13.pdf" -> parts ["MPSA13", ...]).
    # check() then decides whether it is compatible (same captions and curve counts).
    stem = pdf.stem.upper()
    for p, m in maps:
        if stem in {str(x).upper() for x in (m.get("pdf") or {}).get("parts", [])}:
            return p
    return None


def check(pdf_path, map_path=None) -> dict:
    """Verify a map against a PDF. Returns {ok, match, map, problems}."""
    import datasheet_pdf as dpdf  # local import: validate() works without PyMuPDF

    map_path = Path(map_path) if map_path else find_map(pdf_path)
    if map_path is None:
        return {"ok": False, "match": None, "map": None, "problems": ["no map for this PDF"]}
    try:
        m = json.loads(Path(map_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {"ok": False, "match": None, "map": str(map_path), "problems": [f"unreadable map: {e}"]}
    problems = validate(m)
    if problems:
        return {"ok": False, "match": None, "map": str(map_path), "problems": problems}

    match = "exact" if sha256(pdf_path) == m["pdf"]["sha256"] else "compatible"
    captions = {f["number"]: f["title"] for f in dpdf.list_figures(str(pdf_path))}
    for f in m["figures"]:
        n = f["number"]
        if n not in captions:
            problems.append(f"Figure {n}: not found in this PDF")
            continue
        if _norm(captions[n]) != _norm(f["caption"]):
            problems.append(f"Figure {n}: caption is {captions[n]!r}, map says {f['caption']!r}")
            continue
        if f.get("has_curves"):
            got = len(dpdf.extract_curve(str(pdf_path), n).get("curves") or [])
            if got != f["curve_count"]:
                problems.append(f"Figure {n}: extract_curve finds {got} curves, map says {f['curve_count']}")
    return {"ok": not problems, "match": match if not problems else None,
            "map": str(map_path), "problems": problems}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="verify the map of a PDF (found automatically or given)")
    c.add_argument("pdf")
    c.add_argument("--map", default=None)
    v = sub.add_parser("validate", help="check a map's structure only (no PDF needed)")
    v.add_argument("map")
    a = ap.parse_args(argv)
    if a.cmd == "validate":
        problems = validate(json.loads(Path(a.map).read_text(encoding="utf-8")))
        res = {"ok": not problems, "problems": problems}
    else:
        res = check(a.pdf, a.map)
    print(json.dumps(res, indent=1))  # ASCII-escaped: safe on any console code page
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
