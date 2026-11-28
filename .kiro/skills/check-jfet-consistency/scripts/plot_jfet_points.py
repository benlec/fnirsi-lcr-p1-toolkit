"""Overlay one or more measured JFET points on a datasheet figure ("carnet de sante" plot).

JFET counterpart of check-bjt-consistency/scripts/plot_on_curve.py. Same rasterisation
(like datasheet-explorer's render_figure) and same calibrated-axis placement
(datasheet_pdf._axis_ticks + _fit_axis, log or linear per axis), but:
  - several points per figure (a transfer curve takes Idss, self-bias and pinch-off together);
  - coordinates are in the figure's own X/Y units (V, mA, ohm), negative values allowed on a
    linear axis (onsemi transfer curves run from -VGS(off) to 0);
  - --y-scale for twin-axis figures. Only the LEFT Y axis is calibrated; to plot a value read
    on a right-hand axis, pass the factor right->left (MPF4393 Figure 10: VGS(off) 0..10 V on
    the right, rds(on) 0..100 ohm on the left, so --y-scale 10).

Deterministic, no network, no MCP.

Usage (from the repo root):
  uv run --no-project --with pymupdf --with pillow python \
    .kiro/skills/check-jfet-consistency/scripts/plot_jfet_points.py \
    datasheets/MPF4393.pdf 10 --point 18.7,1.77,"VGS(off) #11" --y-scale 10 -o out.png

  --point X,Y[,LABEL] is repeatable. Prints a JSON summary (axis kinds/ranges, each marker's
  pixel and in_axis_range). Exit code 1 if the figure is missing or not calibratable (no PNG).
"""
from __future__ import annotations

import argparse
import io
import json
import math
import sys
from pathlib import Path

# <repo>/.kiro/skills/check-jfet-consistency/scripts/plot_jfet_points.py -> <repo>/datasheet-explorer
_LIB = Path(__file__).resolve().parents[4] / "datasheet-explorer"
sys.path.insert(0, str(_LIB))

import fitz  # noqa: E402  (pymupdf)
from PIL import Image, ImageDraw  # noqa: E402

import datasheet_pdf as dp  # noqa: E402

_COLOURS = [(220, 0, 0), (0, 90, 220), (0, 150, 0), (200, 0, 200)]


def _inverse(mapper, kind, p_a, p_b):
    """value->pixel from a pixel->value mapper (pixel = a*T(value) + b, T = log10 or identity)."""
    t = math.log10 if kind == "log" else (lambda v: v)
    ta, tb = t(mapper(p_a)), t(mapper(p_b))
    a = (p_b - p_a) / (tb - ta)
    b = p_a - a * ta

    def to_pixel(v):
        if kind == "log" and v <= 0:
            raise ValueError(f"value {v} cannot be placed on a log axis")
        return a * t(v) + b
    return to_pixel


def _parse_point(text: str):
    parts = text.split(",", 2)
    if len(parts) < 2:
        raise argparse.ArgumentTypeError(f"--point needs X,Y[,LABEL], got {text!r}")
    return float(parts[0]), float(parts[1]), (parts[2] if len(parts) == 3 else None)


def plot_points(pdf_path, number, points, out_png, y_scale=1.0, zoom=3.0) -> dict:
    """Render Figure `number` with one marker per (x, y, label); y is multiplied by y_scale."""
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
        xvals = [v for v, _ in x_ticks]
        yvals = [v for v, _ in y_ticks]
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=region)
        placed = []
        for x, y, label in points:
            yp = y * y_scale
            mx = x_to_px(x) * zoom - pix.x
            my = y_to_px(yp) * zoom - pix.y
            placed.append({"x": x, "y": y, "y_plotted": yp, "label": label,
                           "marker_px": [round(mx, 1), round(my, 1)],
                           "in_axis_range": (min(xvals) <= x <= max(xvals))
                           and (min(yvals) <= yp <= max(yvals))})
    finally:
        doc.close()

    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    draw = ImageDraw.Draw(img)
    r = max(6, round(3 * zoom))
    arm = r * 3
    w = max(2, round(zoom * 0.8))
    for i, p in enumerate(placed):
        c = _COLOURS[i % len(_COLOURS)]
        mx, my = p["marker_px"]
        draw.line([(mx - arm, my), (mx + arm, my)], fill=c, width=w)
        draw.line([(mx, my - arm), (mx, my + arm)], fill=c, width=w)
        draw.ellipse([mx - r, my - r, mx + r, my + r], outline=c, width=w)
        if p["label"]:
            draw.text((mx + r + 4, my - r - 14), p["label"], fill=c)
    Path(out_png).parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG")
    return {
        "png": str(Path(out_png).resolve()),
        "figure": number,
        "title": fig["title"],
        "page": fig["page"],
        "axes": {"x": {"kind": xkind, "range": [min(xvals), max(xvals)]},
                 "y": {"kind": ykind, "range": [min(yvals), max(yvals)]}},
        "y_scale": y_scale,
        "points": placed,
        "image_size": list(img.size),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pdf", help="datasheet PDF (vector)")
    ap.add_argument("figure", type=int, help="figure number N of 'Figure N'")
    ap.add_argument("--point", type=_parse_point, action="append", required=True,
                    help="X,Y[,LABEL] in the figure's units; repeatable")
    ap.add_argument("--y-scale", type=float, default=1.0,
                    help="multiply Y before placing (twin-axis figures: right->left factor)")
    ap.add_argument("-o", "--out", required=True, help="output PNG path")
    ap.add_argument("--zoom", type=float, default=3.0)
    a = ap.parse_args(argv)
    try:
        summary = plot_points(a.pdf, a.figure, a.point, a.out, a.y_scale, a.zoom)
    except (LookupError, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
