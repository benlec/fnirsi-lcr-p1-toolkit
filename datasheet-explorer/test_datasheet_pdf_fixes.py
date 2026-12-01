"""Unit tests for datasheet_pdf.py fixes found on the pedal-parts survey (2026-11). No PDF needed.

Run from datasheet-explorer/:
    uv run --no-project --with pytest --with pymupdf pytest test_datasheet_pdf_fixes.py -v
"""
import math

import datasheet_pdf as d


def test_negative_log_axis_keeps_sign():
    # PNP figures (onsemi BC557C) label the Ic axis -0.2 ... -200 mA on a log scale.
    vals = [-0.2, -0.5, -1.0, -2.0, -5.0, -10.0, -20.0, -50.0, -100.0, -200.0]
    ticks = [(v, 100 + 50 * math.log10(-v)) for v in vals]
    mapper, kind = d._fit_axis(ticks)
    assert kind == "log"
    assert abs(mapper(100 + 50 * math.log10(3.0)) - (-3.0)) < 1e-6


def test_positive_and_linear_axes_unchanged():
    lin = [(v, 10 + 4 * v) for v in (0, 25, 50, 75, 100)]
    m, kind = d._fit_axis(lin)
    assert kind == "linear" and abs(m(10 + 4 * 60) - 60) < 1e-6
    log = [(v, 7 * math.log10(v)) for v in (0.1, 1, 10, 100)]
    m, kind = d._fit_axis(log)
    assert kind == "log" and abs(m(7 * math.log10(5)) - 5) < 1e-6


def test_has_title():
    assert not d._has_title("Figure 1.")
    assert not d._has_title("Figure 12:")
    assert d._has_title("Figure 1. Normalized DC Current Gain")
    assert d._has_title("Fig. 3 DC current gain")


def test_suffix_regex():
    m = d._NUM_SUFFIX_RE.match("200k")
    assert m and m.group(1) == "200" and d._SUFFIX[m.group(2)] == 1e3
    assert d._NUM_SUFFIX_RE.match("1.0M") and not d._NUM_SUFFIX_RE.match("k")


def test_split_segments_u_turn():
    # Curve A drawn right-to-left, a short vertical pen step, then curve B left-to-right
    # (MPSA13 Fig 8). Each half must come back as its own segment.
    a = [(300 - 10 * i, 100 + i) for i in range(20)]           # x 300 -> 110
    b = [(110 + 10 * i, 160 + i) for i in range(20)]           # x 110 -> 300, 50 px lower
    segs = d._split_segments(a + b)
    assert len(segs) == 2 and segs[0][0] == a[0] and segs[1][0] == b[0]


def test_split_segments_keeps_one_steep_curve():
    # A single curve with a steep drop near its end must NOT be split (no direction reversal).
    c = [(100 + 10 * i, 100 + i) for i in range(20)] + [(301, 160), (302, 200), (303, 240)]
    assert len(d._split_segments(c)) == 1


def _plot_page():
    """A synthetic page: two titled plots, no 'Figure N' caption (Fairchild layout)."""
    import fitz
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    for x0, title in ((100, ("Typical Pulsed Current Gain", "vs Collector Current")),
                      (340, ("Collector-Emitter Saturation", "Voltage vs Collector Current"))):
        page.draw_rect(fitz.Rect(x0, 180, x0 + 160, 280), color=(0, 0, 0))
        for i, line in enumerate(title):
            page.insert_text((x0 + 10, 150 + 12 * i), line, fontname="helvetica-bold", fontsize=9.6)
    return doc


def test_titled_plots_found_above_frame():
    doc = _plot_page()
    found = d._titled_plots(doc[0])
    assert [t for t, *_ in found] == ["Typical Pulsed Current Gain vs Collector Current",
                                      "Collector-Emitter Saturation Voltage vs Collector Current"]
    reg = found[0][3]
    assert reg[1] > 150 and reg[3] > 280      # region starts under the title, ends under the frame


def test_list_figures_numbers_titled_graphs(tmp_path):
    p = tmp_path / "x.pdf"
    _plot_page().save(str(p))
    figs = d.list_figures(str(p))
    assert [(f["number"], f["captioned"]) for f in figs] == [(1, False), (2, False)]
    assert figs[0]["region"] is not None


def test_captioned_pdf_unchanged_by_title_scan(tmp_path):
    import fitz
    doc = _plot_page()
    doc[0].insert_text((110, 300), "Figure 3. DC Current Gain", fontname="helvetica-bold", fontsize=9.6)
    p = tmp_path / "c.pdf"
    doc.save(str(p))
    figs = d.list_figures(str(p))
    assert [(f["number"], f["captioned"]) for f in figs] == [(3, True)]   # no title scan
