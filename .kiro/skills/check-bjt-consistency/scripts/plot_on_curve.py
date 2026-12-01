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
import re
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


def _curve_value(points, x, log_x):
    """Interpolate a curve [[x, y], ...] at x (in log10(x) when the X axis is log).
    Returns None outside the curve's x span."""
    pts = sorted(points)
    if not pts or not (pts[0][0] <= x <= pts[-1][0]):
        return None
    t = (lambda v: math.log10(v)) if log_x else (lambda v: v)
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        if xa <= x <= xb:
            if xb == xa:
                return ya
            f = (t(x) - t(xa)) / (t(xb) - t(xa))
            return ya + f * (yb - ya)
    return pts[-1][1]


def _curve_meanings(pdf_path: str, number: int) -> dict:
    """{order: meaning} from the PDF map, when a valid one exists; else {}."""
    try:
        import pdf_map
        chk = pdf_map.check(pdf_path)
        if not chk.get("ok"):
            return {}
        m = json.loads(Path(chk["map"]).read_text(encoding="utf-8"))
        fig = next((f for f in m["figures"] if f["number"] == number), None)
        return {c["order"]: c["meaning"] for c in (fig or {}).get("curves", [])}
    except Exception:
        return {}


def plot_on_curve(pdf_path: str, number: int, ic_ma: float, y: float, out_png: str,
                  zoom: float = 3.0, label: str | None = None,
                  extra: list | None = None, main_marker: bool = True,
                  legend: list | None = None) -> dict:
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
        extra_px = [(x_to_px(e[0]), y_to_px(e[1]), e[2], e[3]) for e in (extra or [])]
        in_range = (min(xvals) <= ic_ma <= max(xvals)) and (min(yvals) <= y <= max(yvals))

        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=region)
        # pixmap origin (pix.x, pix.y) is the clip's top-left in zoomed page coordinates
        mx = px_page * zoom - pix.x
        my = py_page * zoom - pix.y
        extra_px = [(ex * zoom - pix.x, ey * zoom - pix.y, c, l) for ex, ey, c, l in extra_px]
        # top-left corner of the plotting area (first X tick, top Y tick), for the legend
        plot_tl = (min(p for _, p in x_ticks) * zoom - pix.x, min(p for _, p in y_ticks) * zoom - pix.y)
    finally:
        doc.close()

    # Typical-curve values at each point's Ic, so the caller judges by numbers, not by eye.
    curves = (dp.extract_curve(pdf_path, number).get("curves") or [])
    meanings = _curve_meanings(pdf_path, number)
    pts_in = ([(ic_ma, y, label)] if main_marker else []) + [(e[0], e[1], e[3]) for e in (extra or [])]
    per_point = []
    for px_, py_, lab in pts_in:
        vals = {}
        for i, c in enumerate(curves, 1):
            v = _curve_value(c["points"], px_, xkind == "log")
            if v is not None:
                vals[meanings.get(i, f"curve {i}")] = round(v, 3)
        # the room-temperature curve: "25 °C", "+25°C", "TJ = 25 °C" -- but not "125 °C"
        ref = next((v for k, v in vals.items() if re.search(r"(?<![\d.])\+?25\s*°", k)), None)
        out = []
        if px_ < min(xvals): out.append(f"x below the chart ({px_} < {min(xvals)} mA)")
        if px_ > max(xvals): out.append(f"x above the chart ({px_} > {max(xvals)} mA)")
        if py_ < min(yvals): out.append(f"y below the chart ({py_} < {min(yvals)})")
        if py_ > max(yvals): out.append(f"y above the chart ({py_} > {max(yvals)})")
        per_point.append({"label": lab, "ic_ma": px_, "y": py_, "plotted": not out,
                          "off_chart": out, "curves_at_ic": vals,
                          "ratio_to_25C": round(py_ / ref, 3) if ref else None})

    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    draw = ImageDraw.Draw(img)
    red = (220, 0, 0)
    r = max(6, round(3 * zoom))          # circle radius
    arm = r * 3                          # crosshair half-length
    w = max(2, round(zoom * 0.8))        # line width
    if main_marker and in_range:
        draw.line([(mx - arm, my), (mx + arm, my)], fill=red, width=w)
        draw.line([(mx, my - arm), (mx, my + arm)], fill=red, width=w)
        draw.ellipse([mx - r, my - r, mx + r, my + r], outline=red, width=w)
        if label:
            draw.text((mx + r + 4, my - r - 14), label, fill=red)
    font = _font(max(12, round(4 * zoom)))
    placed = []                                  # label boxes already drawn
    xr = (min(xvals), max(xvals)); yr = (min(yvals), max(yvals))
    for (ex, ey, c, l), e in zip(extra_px, extra or []):
        if not (xr[0] <= e[0] <= xr[1] and yr[0] <= e[1] <= yr[1]):
            continue                         # off the chart: reported in "points", not drawn
        draw.line([(ex - arm, ey), (ex + arm, ey)], fill=c, width=w)
        draw.line([(ex, ey - arm), (ex, ey + arm)], fill=c, width=w)
        if l:
            tw, th = _text_size(draw, l, font)
            # try right, left, above, below the cross, then step outward, until it fits
            for k in range(8):
                step = k // 4 * (th + 2)
                cand = [(ex + arm + 3 + step, ey - th - 2), (ex - arm - 3 - tw - step, ey - th - 2),
                        (ex - tw / 2, ey - arm - th - 2 - step), (ex - tw / 2, ey + arm + 2 + step)][k % 4]
                box = (cand[0], cand[1], cand[0] + tw, cand[1] + th)
                if all(box[2] < q[0] or box[0] > q[2] or box[3] < q[1] or box[1] > q[3] for q in placed):
                    break
            placed.append(box)
            draw.rectangle(box, fill=(255, 255, 255))
            draw.text((box[0], box[1]), l, fill=c, font=font)
    if legend:                                   # [(colour, text), ...] in the top-left corner
        lx, ly = plot_tl[0] + 6 + 4, plot_tl[1] + 6 + 4
        rows = [(c, t) for c, t in legend]
        tw = max(_text_size(draw, t, font)[0] for _, t in rows)
        th = _text_size(draw, "Ag", font)[1]
        draw.rectangle((lx - 4, ly - 4, lx + arm + 8 + tw + 4, ly + len(rows) * (th + 4)),
                       fill=(255, 255, 255), outline=(0, 0, 0))
        for i, (c, t) in enumerate(rows):
            yy = ly + i * (th + 4) + th / 2
            draw.line([(lx, yy), (lx + arm, yy)], fill=c, width=w)
            draw.line([(lx + arm / 2, yy - th / 2), (lx + arm / 2, yy + th / 2)], fill=c, width=w)
            draw.text((lx + arm + 8, yy - th / 2), t, fill=c, font=font)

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
        "points": per_point,
    }


def _font(size):
    from PIL import ImageFont
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _text_size(draw, text, font):
    x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font)
    return x1 - x0, y1 - y0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("pdf", help="datasheet PDF (vector)")
    ap.add_argument("figure", type=int, help="figure number N of 'Figure N'")
    ap.add_argument("--ic-ma", type=float, default=None, help="measured collector current, mA")
    ap.add_argument("--y", type=float, default=None,
                    help="Y value: measured hFE (absolute axis) or measured/reference (normalized)")
    ap.add_argument("-o", "--out", required=True, help="output PNG path")
    ap.add_argument("--point", action="append", default=[],
                    help="extra cross IC_MA,Y,COLOR[,LABEL] (COLOR green|red|blue); repeatable. "
                         "Without --ic-ma/--y only these crosses are drawn.")
    ap.add_argument("--legend", action="append", default=[],
                    help="legend row COLOR,TEXT (e.g. 'green,DasMusikDing #31-33'); repeatable")
    ap.add_argument("--zoom", type=float, default=3.0)
    ap.add_argument("--label", default=None, help="optional text next to the marker")
    a = ap.parse_args(argv)
    cols = {"green": (0, 150, 0), "red": (220, 0, 0), "blue": (0, 80, 220),
            "orange": (230, 120, 0), "purple": (140, 0, 170), "black": (0, 0, 0)}
    extra = []
    for p in a.point:
        ic, yy, col, *lab = p.split(",", 3)
        extra.append((float(ic), float(yy), cols[col], lab[0] if lab else None))
    main_marker = a.ic_ma is not None and a.y is not None
    if not main_marker:
        if not extra:
            ap.error("give --ic-ma and --y, or at least one --point")
        a.ic_ma, a.y = extra[0][0], extra[0][1]
    try:
        legend = [(cols[c.split(",", 1)[0]], c.split(",", 1)[1]) for c in a.legend]
        summary = plot_on_curve(a.pdf, a.figure, a.ic_ma, a.y, a.out, a.zoom, a.label, extra,
                                main_marker, legend)
    except (LookupError, ValueError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
