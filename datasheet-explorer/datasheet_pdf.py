"""Core PDF-figure logic for the datasheet-explorer MCP (no MCP, no I/O side effects).

Reads a datasheet PDF and lets a caller work with its figures: list them, locate one,
render it to an image, and (later) extract the data series of its curves. PyMuPDF only
for now; raster-curve digitisation (numpy/Pillow) comes when the vector path is complete.

Why this exists: datasheets.md gives the datasheet's text/tables and the figure *images*,
but not the *data* behind a plotted curve. To place a measured value on a datasheet curve
("is my part in the clear?") we must turn the curve back into numbers. This module is that
turning, kept pure so it can be unit-tested without a running MCP.

Status of each capability (be honest, do not oversell):
  - list_figures      : PROVEN on real datasheets (2N5089, MPF4393).
  - render_figure     : PROVEN (renders the figure's page-region to PNG).
  - extract_curve     : NOT DONE YET. Vector extraction is demonstrated (PyMuPDF get_drawings
                        isolates a curve by dropping grid lines via x-monotonicity) but axis
                        calibration (log scales) and the raster path are not implemented.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from typing import Optional

import fitz  # pymupdf


# A real figure caption starts a line with "Figure N" and is immediately followed by the
# figure's title (a period, or the title text), e.g. "Figure 8. Effect of Gate-Source Voltage".
# It is NOT a mid-sentence mention ("Figure 10 shows the relationship...") nor a cross-reference
# ("(See Figure 2)"). Anchor to the start and require the caption shape.
_FIG_RE = re.compile(r"^\s*Figure\s+(\d+)\s*[.:]", re.IGNORECASE)
# Words that, right after "Figure N", mark a running-text sentence rather than a caption.
_FIG_SENTENCE = re.compile(r"^\s*Figure\s+\d+\s+(shows?|is|are|gives?|illustrates?|represents?|"
                           r"and|to|of|for|the|relates?|plots?|displays?)\b", re.IGNORECASE)
_SEE_FIG_RE = re.compile(r"\bsee\s+figure\b", re.IGNORECASE)


@dataclass
class Figure:
    number: int          # the N in "Figure N"
    title: str           # full caption text, e.g. "Figure 8. DC Current Gain"
    page: int            # 1-based page number
    caption_x: float     # caption centre x (PDF points) — the figure sits near this column
    caption_y: float     # caption top y (PDF points) — the graph is usually just above

    def as_dict(self):
        return asdict(self)


def list_figures(pdf_path: str) -> list[dict]:
    """Return every 'Figure N' caption in the PDF, in document order.

    Each entry: {number, title, page, caption_x, caption_y}. The caption position lets a later
    step delimit the figure's graph region (the plot usually sits just above its caption, and
    neighbouring captions bound its column). Proven on the 2N5089 (12 figures) and MPF4393.
    """
    doc = fitz.open(pdf_path)
    figures: list[Figure] = []
    try:
        for pno in range(doc.page_count):
            page = doc[pno]
            d = page.get_text("dict")
            for blk in d.get("blocks", []):
                for line in blk.get("lines", []):
                    text = "".join(sp["text"] for sp in line.get("spans", []))
                    m = _FIG_RE.match(text)
                    if not m:
                        continue
                    if _SEE_FIG_RE.search(text) or _FIG_SENTENCE.match(text):
                        continue  # cross-reference or running-text mention, not a caption
                    x0, y0, x1, y1 = line["bbox"]
                    figures.append(Figure(
                        number=int(m.group(1)),
                        title=text.strip(),
                        page=pno + 1,
                        caption_x=round((x0 + x1) / 2, 1),
                        caption_y=round(y0, 1),
                    ))
    finally:
        doc.close()
    # de-duplicate by figure number across the whole document: keep the first real caption for
    # each N (a caption may repeat, e.g. a torn two-line title, or appear once per page).
    seen = set()
    out = []
    for f in figures:
        if f.number not in seen:
            seen.add(f.number)
            out.append(f.as_dict())
    return out


def _find_figure(figures: list[dict], number: int) -> Optional[dict]:
    return next((f for f in figures if f["number"] == number), None)


def _figure_region(doc, figures: list[dict], fig: dict) -> "fitz.Rect":
    """Delimit the graph region of one figure.

    Heuristic validated on real datasheets: the plot sits ABOVE its caption. The region is
    bounded below by the caption, on the sides by the mid-points to same-row neighbouring
    captions, and above by the previous caption row (or the page top).
    """
    page = doc[fig["page"] - 1]
    W = page.rect.width
    cap_y = fig["caption_y"]
    cap_x = fig["caption_x"]

    same_page = [f for f in figures if f["page"] == fig["page"]]
    ROW = 25  # captions within this many points vertically are "the same row"
    same_row = sorted([f for f in same_page if abs(f["caption_y"] - cap_y) < ROW],
                      key=lambda f: f["caption_x"])
    xs = [f["caption_x"] for f in same_row]
    i = next(k for k, f in enumerate(same_row) if f["number"] == fig["number"])
    left = (xs[i - 1] + xs[i]) / 2 if i > 0 else 36
    right = (xs[i] + xs[i + 1]) / 2 if i < len(xs) - 1 else W - 36

    # top bound: the nearest caption row above this one, else the page top
    rows_above = [f["caption_y"] for f in same_page if f["caption_y"] < cap_y - ROW]
    top = max(rows_above) if rows_above else 45
    bottom = cap_y - 4  # stop just above the caption text
    return fitz.Rect(left - 6, top, right + 6, bottom)


# Accept an optional leading sign, either ASCII '-' or the Unicode minus U+2212 that
# datasheets often use on axis labels (e.g. a JFET transfer axis runs 0 down to -1.2 V).
_NUM_RE = re.compile(r"^[-\u2212]?\d+(\.\d+)?$")


def _clean_label(t: str) -> str:
    """Normalise a tick label: drop control/format glyphs some PDFs wedge into a label
    (e.g. '-\\x020.8' for -0.8, or '\\x021.2'), unify the Unicode minus U+2212 to ASCII '-',
    and remove spaces. Leaves a plain signed number like '-0.8' or '1.2'.
    """
    out = []
    for ch in t:
        if ch in "\u2212":          # Unicode minus -> ASCII
            out.append("-")
        elif ch.isdigit() or ch in ".-":
            out.append(ch)
        # everything else (control chars \x02, spaces, letters) is dropped
    return "".join(out)


def _parse_num(t: str) -> float:
    """Float of a (already cleaned) tick label."""
    return float(t)


def _grid_lines(page, region):
    """Return (vlines, hlines): x-pixels of long vertical gridlines and y-pixels of long
    horizontal ones, inside region. The gridline is the true tick reference; a label's text
    box is offset from it (baseline/width), so calibrating on labels alone biases the axis.
    """
    w = region.x1 - region.x0
    h = region.y1 - region.y0
    vset, hset = {}, {}
    for dr in page.get_drawings():
        for it in dr.get("items", []):
            if it[0] != "l":
                continue
            p1, p2 = it[1], it[2]
            if not (region.intersects(fitz.Rect(min(p1.x, p2.x), min(p1.y, p2.y),
                                                max(p1.x, p2.x) + 0.1, max(p1.y, p2.y) + 0.1))):
                continue
            if abs(p1.x - p2.x) < 0.5 and abs(p2.y - p1.y) > 0.5 * h:   # vertical, tall
                k = round((p1.x + p2.x) / 2, 1)
                vset[k] = vset.get(k, 0) + abs(p2.y - p1.y)
            elif abs(p1.y - p2.y) < 0.5 and abs(p2.x - p1.x) > 0.5 * w:  # horizontal, wide
                k = round((p1.y + p2.y) / 2, 1)
                hset[k] = hset.get(k, 0) + abs(p2.x - p1.x)
    return sorted(vset), sorted(hset)


def _snap(pos, lines, tol):
    """Snap a label position to the nearest gridline within tol pixels; else keep it."""
    if not lines:
        return pos
    near = min(lines, key=lambda g: abs(g - pos))
    return near if abs(near - pos) <= tol else pos


def _axis_ticks(page, region):
    """Collect numeric tick labels inside region and return (x_ticks, y_ticks).

    Each tick is (value, pixel). The pixel is snapped to the nearest major gridline: a label's
    text box centre is offset from the gridline it marks (the Y labels here sit ~2 px above
    their line), so snapping to the real gridline removes a systematic axis bias.
    """
    # Use word boxes; some PDFs split a negative tick into a lone '-' word and the digits word
    # (e.g. a JFET transfer axis '-1.2'), so merge a minus sitting just left of a number on the
    # same baseline before matching.
    words = []
    for w in page.get_text("words"):
        x0, y0, x1, y1, txt = w[0], w[1], w[2], w[3], w[4]
        bx = fitz.Rect(x0, y0, x1, y1)
        if region.intersects(bx):
            words.append((txt, x0, x1, (x0 + x1) / 2, (y0 + y1) / 2, y1 - y0))
    minus = {"-", "\u2212"}
    toks = []
    for i, (txt, x0, x1, cx, cy, hgt) in enumerate(words):
        stripped = "".join(c for c in txt if not (c.isspace() or ord(c) < 0x20))
        if any(c.isalpha() for c in stripped):
            continue                       # has letters -> not a tick (e.g. '15', 'VGS')
        t = _clean_label(txt)
        if txt in minus:
            continue                       # a bare minus is handled as a prefix below
        if not _NUM_RE.match(t) or t in ("", "-"):
            continue
        lx = x0
        # if a lone minus sits just to the left on the same row, make this value negative
        for mtxt, mx0, mx1, mcx, mcy, mh in words:
            if mtxt in minus and abs(mcy - cy) < 3 and 0 <= (x0 - mx1) < 6:
                t = "-" + t.lstrip("-")
                lx = mx0
                break
        toks.append((_parse_num(t), (lx + x1) / 2, cy))
    vlines, hlines = _grid_lines(page, region)
    # X axis: the row (constant y) with the most tokens; snap each label's cx to a vertical line
    rows = {}
    for v, cx, cy in toks:
        rows.setdefault(round(cy / 4) * 4, []).append((v, cx))
    x_row = max(rows.values(), key=len) if rows else []
    x_row = [(v, _snap(cx, vlines, 6)) for v, cx in x_row]
    # Y axis: the column with the most tokens; snap each label's cy to a horizontal line
    cols = {}
    for v, cx, cy in toks:
        cols.setdefault(round(cx / 4) * 4, []).append((v, cy))
    y_col = max(cols.values(), key=len) if cols else []
    y_col = [(v, _snap(cy, hlines, 6)) for v, cy in y_col]
    return sorted(x_row, key=lambda a: a[1]), sorted(y_col, key=lambda a: a[1])


def _fit_axis(ticks):
    """Given [(value, pixel), ...], decide linear vs log and return a mapper pixel->value.

    We fit  pixel = a * T(value) + b  where T is identity (linear axis) or log10 (log axis),
    pick the transform with the better R^2, then invert: value = Tinv((pixel - b) / a).
    Returns (mapper, kind) or (None, None) if under-determined.
    """
    import math
    if len(ticks) < 2:
        return None, None

    def fit(tvals, pix):
        # least squares pix = a*tval + b, with R^2 on pix
        n = len(tvals); st = sum(tvals); sp = sum(pix)
        stt = sum(t*t for t in tvals); stp = sum(t*p for t, p in zip(tvals, pix))
        denom = n*stt - st*st
        if denom == 0:
            return None
        a = (n*stp - st*sp) / denom
        b = (sp - a*st) / n
        mean = sp / n
        ss_tot = sum((p-mean)**2 for p in pix) or 1e-9
        ss_res = sum((p-(a*t+b))**2 for t, p in zip(tvals, pix))
        return a, b, 1 - ss_res/ss_tot

    def robust_fit(tvals, pix):
        """Fit, then iteratively drop the single worst-residual tick and refit, as long as the
        worst residual is far above the median. Mis-centred wide labels (e.g. '0.05','0.5','5.0')
        get removed this way; evenly-spaced ticks make the remainder a clean line."""
        idx = list(range(len(tvals)))
        f = fit([tvals[i] for i in idx], [pix[i] for i in idx])
        if f is None:
            return None
        # A real printed axis fits its ticks to well under a pixel; residuals of several
        # pixels mean a mis-placed label (seen on onsemi's '0.05'/'0.5'/'5.0'). Drop the
        # worst tick and refit while any residual stays above a small pixel tolerance, so
        # a few bad labels cannot tilt the line. Keep at least 4 ticks.
        while len(idx) > 4:
            a, b, _ = f
            resid = sorted(((abs(pix[i] - (a*tvals[i] + b)), i) for i in idx))
            worst_r, worst_i = resid[-1]
            if worst_r < 2.0:            # fit is already sub-2px: good line
                break
            idx = [i for i in idx if i != worst_i]
            f = fit([tvals[i] for i in idx], [pix[i] for i in idx]) or f
        return f

    # Linear fit uses every tick (an axis may include 0 or negatives, e.g. a JFET transfer
    # axis 0 down to -1.2 V). Log fit only applies when every tick is strictly positive.
    vals = [v for v, p in ticks]
    pix = [p for v, p in ticks]
    lin = robust_fit(vals, pix)                                  # linear transform
    pos = [(v, p) for v, p in ticks if v > 0]
    log = (robust_fit([math.log10(v) for v, p in pos], [p for v, p in pos])
           if len(pos) == len(ticks) and len(pos) >= 2 else None)

    use_log = log is not None and (lin is None or log[2] >= lin[2])
    chosen = log if use_log else lin
    if chosen is None or chosen[0] == 0:
        return None, None
    a, b, _ = chosen
    if use_log:
        def mapper(p, a=a, b=b):
            return 10 ** ((p - b) / a)
        return mapper, "log"
    else:
        def mapper(p, a=a, b=b):
            return (p - b) / a
        return mapper, "linear"


def render_figure(pdf_path: str, number: int, zoom: float = 3.0) -> Optional[bytes]:
    """Render the graph region of 'Figure N' as PNG bytes, or None if the figure is unknown.

    Proven approach: delimit the region with _figure_region, then rasterise just that clip.
    zoom=3 gives a crisp image for inspection or raster digitisation.
    """
    doc = fitz.open(pdf_path)
    try:
        figures = list_figures(pdf_path)
        fig = _find_figure(figures, number)
        if fig is None:
            return None
        region = _figure_region(doc, figures, fig)
        pix = doc[fig["page"] - 1].get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=region)
        return pix.tobytes("png")
    finally:
        doc.close()


def _path_points(dr):
    pts = []
    for it in dr["items"]:
        for p in it[1:]:
            if hasattr(p, "x"):
                pts.append((p.x, p.y))
    return pts


def _dedup(pts):
    out = []
    for p in pts:
        if not out or abs(p[0]-out[-1][0]) > 0.1 or abs(p[1]-out[-1][1]) > 0.1:
            out.append(p)
    return out


def _is_grid(pts):
    """A gridline/frame is a single straight axis-aligned segment: all its points share one x
    (vertical) or one y (horizontal) to within about a pixel. A data curve — even a flat hFE
    curve that barely rises — still bends, so its spread off a straight line is larger.

    Earlier this counted 'diagonal' segments, which wrongly discarded nearly-flat curves
    (e.g. the 25 C and -55 C hFE curves of the 2N2222A). Judge straightness instead.
    """
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    xspan, yspan = max(xs) - min(xs), max(ys) - min(ys)
    # perfectly flat horizontal line: wide in x, no spread in y
    if xspan > 10 and yspan < 1.2:
        return True
    # perfectly flat vertical line: tall in y, no spread in x
    if yspan > 10 and xspan < 1.2:
        return True
    # otherwise test collinearity: distance of points from the first->last chord.
    import math
    x0, y0 = pts[0]
    x1, y1 = pts[-1]
    L = math.hypot(x1 - x0, y1 - y0)
    if L < 1e-6:
        return True
    maxd = 0.0
    for x, y in pts:
        d = abs((y1 - y0) * x - (x1 - x0) * y + x1 * y0 - y1 * x0) / L
        maxd = max(maxd, d)
    return maxd < 1.5          # within 1.5 px of a straight line -> grid/frame, not a curve


def _split_segments(pts):
    """Split one polyline into separate curves at big discontinuities.

    A single vector path often strings several data curves together with near-vertical jumps
    (big dy for a small dx) or x back-tracks. Cut there so each returned segment is one curve.
    """
    if len(pts) < 2:
        return [pts]
    # The pen draws each curve as one continuous sweep, then JUMPS back across the
    # whole plot to start the next (a leap in x over most of the plot width). The normal
    # within-curve steps are small; only the inter-curve jump spans most of the width.
    xs = [p[0] for p in pts]
    span = max(xs) - min(xs)
    if span <= 0:
        return [pts]
    jump = 0.6 * span          # a leap of >60% of the plot width = new curve
    segs, cur = [], [pts[0]]
    for a, b in zip(pts, pts[1:]):
        if abs(b[0] - a[0]) > jump:
            segs.append(cur)
            cur = [b]
        else:
            cur.append(b)
    segs.append(cur)
    return [s for s in segs if len(s) >= 8]


def _is_smooth_curve(pts):
    """True for a real data curve: strongly monotone in x and smooth in y (few direction
    reversals). Rejects saw-tooth paths that join several curves with big vertical jumps.
    """
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    n = len(pts)
    # x must march almost entirely one way (monotone), allowing tiny jitter
    inc = sum(1 for a, b in zip(xs, xs[1:]) if b >= a - 0.2) / (n - 1)
    dec = sum(1 for a, b in zip(xs, xs[1:]) if b <= a + 0.2) / (n - 1)
    if max(inc, dec) < 0.9:
        return False
    # y must be smooth: count sign changes of the y-step; a curve has few, a saw-tooth has many
    steps = [b - a for a, b in zip(ys, ys[1:]) if abs(b - a) > 0.5]
    if len(steps) < 2:
        return True
    reversals = sum(1 for a, b in zip(steps, steps[1:]) if a * b < 0)
    return reversals / len(steps) < 0.3


def extract_curve(pdf_path: str, number: int) -> dict:
    """Extract the data curve(s) of 'Figure N' as calibrated (x, y) series.

    Returns {found, number, axes:{x:{kind},y:{kind}}, curves:[{points:[[x,y],...], n}], note}.
    Calibration uses the figure's own tick labels (log or linear, decided per axis). The grid is
    dropped by x-monotonicity. Values are in the axes' own units (read `axes` for the kind).

    HONEST LIMITS: the series is the manufacturer's TYPICAL curve, an indicator not a proof;
    multiple curves in one figure are returned unlabelled (the caller maps them to conditions via
    the figure legend); vector PDFs only (raster not handled here yet).
    """
    doc = fitz.open(pdf_path)
    try:
        figures = list_figures(pdf_path)
        fig = _find_figure(figures, number)
        if fig is None:
            return {"found": False, "number": number}
        page = doc[fig["page"] - 1]
        region = _figure_region(doc, figures, fig)

        x_ticks, y_ticks = _axis_ticks(page, region)
        xmap, xkind = _fit_axis(x_ticks)
        ymap, ykind = _fit_axis(y_ticks)
        if xmap is None or ymap is None:
            return {"found": True, "number": number, "has_curves": False, "curves": [],
                    "note": "could not read enough axis ticks to calibrate"}

        # plotting-area bounds from the tick extents (so we drop labels/legend outside)
        xpix = [p for _, p in x_ticks]; ypix = [p for _, p in y_ticks]
        plot = fitz.Rect(min(xpix)-4, min(ypix)-4, max(xpix)+4, max(ypix)+4)

        raw = []
        for dr in page.get_drawings():
            pts = _dedup([p for p in _path_points(dr)
                          if plot.x0 <= p[0] <= plot.x1 and plot.y0 <= p[1] <= plot.y1])
            if len(pts) < 8 or _is_grid(pts) or not _is_smooth_curve(pts):
                continue
            raw.extend(_split_segments(pts))

        curves = []
        for seg in raw:
            if len(seg) < 8:
                continue
            series = [[round(xmap(px), 6), round(ymap(py), 6)] for px, py in seg]
            curves.append({"n": len(series), "points": series})

        curves.sort(key=lambda c: c["n"], reverse=True)
        if not curves:
            # Axes calibrated but no usable curve: the region holds no vector data curve. This
            # happens when the caption is actually running text (a body-text "Figure N shows...",
            # not a plotted figure), or the figure is raster, or its curves are outside the region.
            return {"found": True, "number": number, "has_curves": False,
                    "axes": {"x": {"kind": xkind}, "y": {"kind": ykind}},
                    "curves": [],
                    "note": ("No extractable curve in this figure: its axes calibrated but no vector "
                             "data curve was found. The figure may be raster, or this 'Figure N' may "
                             "be a running-text mention rather than a plotted figure. Use "
                             "render_figure to view it and read it by eye.")}
        return {"found": True, "number": number, "has_curves": True,
                "axes": {"x": {"kind": xkind}, "y": {"kind": ykind}},
                "curves": curves,
                "note": ("TYPICAL manufacturer curve(s); multiple curves are unlabelled — map them "
                         "to conditions via the figure legend. Vector PDF only.")}
    finally:
        doc.close()
