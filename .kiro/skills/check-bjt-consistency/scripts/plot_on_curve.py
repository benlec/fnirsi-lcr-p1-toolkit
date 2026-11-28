"""Overlay a measured point on a datasheet figure ("carnet de sante" plot, option A).

Rasterises 'Figure N' of a vector datasheet PDF exactly like datasheet-explorer's
render_figure, then draws a red crosshair + circle at the measured point. The marker is
placed with the figure's own calibrated axis maps (datasheet_pdf._axis_ticks + _fit_axis,
log or linear per axis), so it lands where the datasheet's curves would put that value.

Deterministic: same PDF, figure, point and zoom give the same PNG. No network, no MCP.

The Y value is taken as given. The caller decides it:
  - absolute hFE axis  -> y = measured hFE
  - normalized axis    -> y = measured hFE / reference hFE (the datasheet's specced value
                          that the figure is normalized to)

Usage (from the repo root):
  uv run --no-project --with pymupdf --with pillow python \
    .kiro/skills/check-bjt-consistency/scripts/plot_on_curve.py \
    datasheets/2N5089.pdf 8 --ic-ma 2.0 --y 0.98 -o out.png [--label "2N5089 #12"]

Prints a JSON summary on stdout: axis kinds, the marker pixel, and whether the point lies
inside the plotted axis range. Exit code 1 if the figure is missing or its axes cannot be
calibrated (no PNG is written then).
"""
from __future__ import annotations

import argparse
import io
import json
import math
import sys
from pathlib import Path

# datasheet-explorer lives at <repo>/datasheet-explorer; this file is
# <repo>/.kiro/skills/check-bjt-consistency/scripts/plot_on_curve.py
_LIB = Path(__file__).resolve().parents[4] / "datasheet-explorer"
sys.path.insert(0, str(_LIB))

import fitz  # noqa: E402  (pymupdf)
from PIL import Image, ImageDraw  # noqa: E402

import datasheet_pdf as dp  # noqa: E402


def _inverse(mapper, kind, p_a, p_b):
    """Return value->pixel for a pixel->value mapper of the given kind.

    The mapper is pixel = a*T(value) + b inverted (T = log10 or identity). Recover a and b
    from two pixels (two tick positions, so no overflow), then apply the forward line.
    """
    t = math.log10 if kind == "log" else (lambda v: v)
    ta, tb = t(mapper(p_a)), t(mapper(p_b))
    a = (p_b - p_a) / (tb - ta)
    b = p_a - a * ta

    def to_pixel(v):
        if kind == "log" and v <= 0:
            raise ValueError(f"value {v} cannot be placed on a log axis")
        return a * t(v) + b
    return to_pixel


def plot_on_curve(pdf_path: str, number: int, ic_ma: float, y: float, out_png: str,
                  zoom: float = 3.0, label: str | None = None) -> dict:
    """Render Figure `number` with a red marker at (ic_ma, y); write PNG to out_png.

    ic_ma is in mA, the unit of the hFE-vs-Ic figures this skill uses. Returns a summary
    dict; raises LookupError when the figure is unknown or its axes cannot be calibrated.
    """
    doc = fitz.open(pdf_path)
    try:
        figures = dp.list_figures(pdf_path)
        fig = dp._find_figure(figures, number)
        if fig is None:
            raise LookupError(f"Figure {number} not found in {pdf_path}")
        page = doc[fig["page"] - 1]
        region = dp._figure_region(doc, figures, fig)

        x_ticks, y_ticks = dp._axis_ticks(page, region)
        xmap, xkind = dp._fit_axis(x_ticks)
        ymap, ykind = dp._fit_axis(y_ticks)
        if xmap is None or ymap is None:
            raise LookupError(f"Figure {number}: not enough axis ticks to calibrate")

        x_to_px = _inverse(xmap, xkind, x_ticks[0][1], x_ticks[-1][1])
        y_to_px = _inverse(ymap, ykind, y_ticks[0][1], y_ticks[-1][1])
        px_page, py_page = x_to_px(ic_ma), y_to_px(y)

        xvals = [v for v, _ in x_ticks]
        yvals = [v for v, _ in y_ticks]
        in_range = (min(xvals) <= ic_ma <= max(xvals)) and (min(yvals) <= y <= max(yvals))

        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=region)
        # pixmap origin (pix.x, pix.y) is the clip's top-left in zoomed page coordinates
        mx = px_page * zoom - pix.x
        my = py_page * zoom - pix.y
    finally:
        doc.close()

    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    draw = ImageDraw.Draw(img)
    red = (220, 0, 0)
    r = max(6, round(3 * zoom))          # circle radius
    arm = r * 3                          # crosshair half-length
    w = max(2, round(zoom * 0.8))        # line width
    draw.line([(mx - arm, my), (mx + arm, my)], fill=red, width=w)
    draw.line([(mx, my - arm), (mx, my + arm)], fill=red, width=w)
    draw.ellipse([mx - r, my - r, mx + r, my + r], outline=red, width=w)
    if label:
        draw.text((mx + r + 4, my - r - 14), label, fill=red)

    Path(out_png).parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG")

    return {
        "png": str(Path(out_png).resolve()),
        "figure": number,
        "title": fig["title"],
        "page": fig["page"],
        "axes": {"x": {"kind": xkind, "range": [min(xvals), max(xvals)]},
                 "y": {"kind": ykind, "range": [min(yvals), max(yvals)]}},
        "point": {"ic_ma": ic_ma, "y": y},
        "marker_px": [round(mx, 1), round(my, 1)],
        "image_size": list(img.size),
        "in_axis_range": in_range,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pdf", help="datasheet PDF (vector)")
    ap.add_argument("figure", type=int, help="figure number N of 'Figure N'")
    ap.add_argument("--ic-ma", type=float, required=True, help="measured collector current, mA")
    ap.add_argument("--y", type=float, required=True,
                    help="Y value: measured hFE (absolute axis) or measured/reference (normalized)")
    ap.add_argument("-o", "--out", required=True, help="output PNG path")
    ap.add_argument("--zoom", type=float, default=3.0)
    ap.add_argument("--label", default=None, help="optional text next to the marker")
    a = ap.parse_args(argv)
    try:
        summary = plot_on_curve(a.pdf, a.figure, a.ic_ma, a.y, a.out, a.zoom, a.label)
    except (LookupError, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
