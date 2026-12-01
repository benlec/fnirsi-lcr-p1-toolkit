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
    # Set only for a graph found by its title (no "Figure N" caption, e.g. Fairchild layouts):
    # the graph's own bounds, used instead of the caption heuristic. captioned=False marks it.
    region: Optional[list] = None
    captioned: bool = True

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
    # de-duplicate by figure number across the whole document. A caption may repeat (a torn
    # two-line title, once per page), and some templates leave an empty "Figure 1." placeholder
    # under a table (onsemi BC237/BC239C) before the real "Figure 1. Normalized DC Current Gain".
    # Keep, for each N, the first caption that has title text after "Figure N."; fall back to
    # the first one when none has.
    best: dict[int, Figure] = {}
    for f in figures:
        cur = best.get(f.number)
        if cur is None or (not _has_title(cur.title) and _has_title(f.title)):
            best[f.number] = f
    keep = {id(f) for f in best.values()}
    out = [f for f in figures if id(f) in keep]
    # Pages with graphs but no "Figure N" caption (Fairchild "Typical Characteristics" pages,
    # 2N4125, BC183...): find each plot frame and the bold title just above it. Only pages that
    # have no captioned figure are scanned, so captioned datasheets are unchanged. Titled
    # graphs are numbered after the last captioned figure, in document order.
    captioned_pages = {f.page for f in out}
    nxt = max((f.number for f in out), default=0) + 1
    doc = fitz.open(pdf_path)
    try:
        for pno in range(doc.page_count):
            if pno + 1 in captioned_pages:
                continue
            for title, cx, ty, reg in _titled_plots(doc[pno]):
                out.append(Figure(number=nxt, title=title, page=pno + 1, caption_x=cx,
                                  caption_y=ty, region=reg, captioned=False))
                nxt += 1
    finally:
        doc.close()
    return [f.as_dict() for f in out]


def _titled_plots(page):
    """Graphs on a page without "Figure N" captions: [(title, title_cx, title_y, region)].

    A plot frame is a cluster of drawings (border, gridlines) at least 80 x 60 pt and narrower
    than 400 pt. Its title is the run of bold 8.5-11.5 pt text lines whose bottom lies within
    45 pt above the frame and that overlap it horizontally (Fairchild: "Typical Pulsed Current
    Gain" / "vs Collector Current" over the plot). The region spans the title bottom to the
    X-axis label under the frame, and the Y tick labels and axis title on its left.
    """
    boxes = []
    for dr in page.get_drawings():
        r = dr["rect"]
        if 80 <= r.width < 400 and r.height >= 60:
            boxes.append(fitz.Rect(r))
    frames = []                                  # merge overlapping boxes into one frame
    for r in sorted(boxes, key=lambda r: -r.get_area()):
        for f in frames:
            if f.intersects(r) and (f & r).get_area() > 0.5 * min(f.get_area(), r.get_area()):
                f |= r
                break
        else:
            frames.append(fitz.Rect(r))
    lines = []
    for blk in page.get_text("dict").get("blocks", []):
        for ln in blk.get("lines", []):
            sp = ln.get("spans") or []
            text = "".join(s["text"] for s in sp).strip()
            if not text or not sp:
                continue
            bold = "bold" in sp[0]["font"].lower() or (sp[0].get("flags", 0) & 16)
            if bold and 8.5 <= sp[0]["size"] <= 11.5:
                lines.append((fitz.Rect(ln["bbox"]), text))
    found = []
    for f in sorted(frames, key=lambda r: (round(r.y0 / 20), r.x0)):
        above = [(r, t) for r, t in lines
                 if 0 <= f.y0 - r.y1 <= 45 and r.x1 > f.x0 and r.x0 < f.x1]
        if not above:
            continue
        above.sort(key=lambda a: a[0].y0)
        title = " ".join(t for _, t in above)
        tb = above[-1][0]
        reg = [round(f.x0 - 30, 1), round(tb.y1 + 1, 1), round(f.x1 + 10, 1), round(f.y1 + 22, 1)]
        found.append((title, round((tb.x0 + tb.x1) / 2, 1), round(above[0][0].y0, 1), reg))
    return found


def _has_title(caption: str) -> bool:
    """True when a caption carries text after its 'Figure N.' label."""
    return bool(re.sub(r"^\s*fig(?:ure)?\.?\s*\d+\s*[.:]?", "", caption, flags=re.I).strip())


def _find_figure(figures: list[dict], number: int) -> Optional[dict]:
    return next((f for f in figures if f["number"] == number), None)


def _figure_region(doc, figures: list[dict], fig: dict) -> "fitz.Rect":
    """Delimit the graph region of one figure.

    Heuristic validated on real datasheets: the plot sits ABOVE its caption. The region is
    bounded below by the caption, on the sides by the mid-points to same-row neighbouring
    captions, and above by the previous caption row (or the page top).
    """
    if fig.get("region"):
        return fitz.Rect(*fig["region"])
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


# SI multiplier a tick label may carry, attached ("200k") or as the next word ("2.0 k").
_SUFFIX = {"k": 1e3, "K": 1e3, "M": 1e6}
_NUM_SUFFIX_RE = re.compile(r"^([-\u2212]?\d+(?:\.\d+)?)([kKM])$")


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
        mult = 1.0
        ms = _NUM_SUFFIX_RE.match(stripped)
        if ms:                             # '200k' -> 200 x 1e3
            stripped, mult = ms.group(1), _SUFFIX[ms.group(2)]
            txt = stripped
        if any(c.isalpha() for c in stripped):
            continue                       # has letters -> not a tick (e.g. '15', 'VGS')
        t = _clean_label(txt)
        if txt in minus:
            continue                       # a bare minus is handled as a prefix below
        if not _NUM_RE.match(t) or t in ("", "-"):
            continue
        lx, rx = x0, x1
        if mult == 1.0:                    # '2.0' followed by a lone 'k' word on the same row
            for stxt, sx0, sx1, scx, scy, sh in words:
                if stxt in _SUFFIX and abs(scy - cy) < 3 and 0 <= (sx0 - x1) < 4:
                    mult, rx = _SUFFIX[stxt], sx1
                    break
        # if a lone minus sits just to the left on the same row, make this value negative
        for mtxt, mx0, mx1, mcx, mcy, mh in words:
            # (mx1 - mx0) <= mh: a horizontal minus glyph's box is taller than wide; the '-' of a
            # rotated axis title ('hFE - TYPICAL ...', 2N4125) is wider than tall and must not
            # turn the bottom tick '50' into -50.
            if mtxt in minus and abs(mcy - cy) < 3 and 0 <= (x0 - mx1) < 6 and (mx1 - mx0) <= mh:
                t = "-" + t.lstrip("-")
                lx = mx0
                break
        toks.append((_parse_num(t) * mult, (lx + rx) / 2, cy, rx))
    vlines, hlines = _grid_lines(page, region)
    # X axis: the row (constant y) with the most tokens; snap each label's cx to a vertical line
    rows = {}
    for v, cx, cy, rx in toks:
        rows.setdefault(round(cy / 4) * 4, []).append((v, cx))
    x_row = max(rows.values(), key=len) if rows else []
    x_row = [(v, _snap(cx, vlines, 6)) for v, cx in x_row]
    # Y axis: the column with the most tokens; snap each label's cy to a horizontal line.
    # Y tick labels are right-aligned against the axis, so group them by their right edge:
    # grouping by centre split '50' from '100'...'250' (2N4125) and lost the bottom tick.
    cols = {}
    for v, cx, cy, rx in toks:
        cols.setdefault(round(rx / 4) * 4, []).append((v, cy))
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
    # A PNP figure may label a log axis with negative values only (-0.2 ... -200 mA): fit the
    # log of the magnitude and give the sign back in the mapper.
    sign = 1.0
    if all(v < 0 for v in vals):
        sign = -1.0
    mag = [(sign * v, p) for v, p in ticks if sign * v > 0]
    log = (robust_fit([math.log10(v) for v, p in mag], [p for v, p in mag])
           if len(mag) == len(ticks) and len(mag) >= 2 else None)

    use_log = log is not None and (lin is None or log[2] >= lin[2])
    chosen = log if use_log else lin
    if chosen is None or chosen[0] == 0:
        return None, None
    a, b, _ = chosen
    if use_log:
        def mapper(p, a=a, b=b, s=sign):
            return s * 10 ** ((p - b) / a)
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
    ys = [p[1] for p in pts]
    yjump = 0.08 * (max(ys) - min(ys))

    def heading(i, step):
        # net x direction of the few points before (step=-1) or after (step=+1) index i
        j = max(0, min(len(pts) - 1, i + step * 5))
        return pts[j][0] - pts[i][0] if step > 0 else pts[i][0] - pts[j][0]

    segs, cur = [], [pts[0]]
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        # A pen that ends one curve at a plot edge and starts the next one back the other
        # way makes a U-turn: a short near-vertical step where the x direction reverses
        # (MPSA13 Fig 8 draws 125 C right-to-left, steps down, then 25 C left-to-right).
        u_turn = (abs(b[0] - a[0]) < 2 and abs(b[1] - a[1]) > yjump
                  and heading(i, -1) * heading(i + 1, +1) < 0)
        if abs(b[0] - a[0]) > jump or u_turn:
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
            if len(pts) < 8 or _is_grid(pts):
                continue
            if _is_smooth_curve(pts):
                raw.extend(_split_segments(pts))
                continue
            # One path may string several curves together (MPSA13 Fig 8: all three temperature
            # curves in one stroke); judged whole it fails the smoothness test. Split it at the
            # inter-curve jumps first, then keep each piece that is itself a smooth curve.
            raw.extend(s for s in _split_segments(pts)
                       if not _is_grid(s) and _is_smooth_curve(s))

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
