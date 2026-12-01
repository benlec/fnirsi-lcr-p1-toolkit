# `extract_curve` — known limitations

What the curve extractor does **not** yet get right, found by running the bench test
(a throwaway `_bench.py` script, not kept in the repo) on the figure that matters per component family across several datasheets.
Read this before trusting an extracted series, and before extending the code.

Scope reminder: curve extraction is only built for **BJT** (hFE vs Ic) and **JFET**
(Id vs Vgs / Rds vs Vgs). Diode, MOSFET, Zener and R/L/C use a datasheet number check, not a
curve, so they are out of scope here. Vector PDFs only — scanned/raster datasheets are not handled.

## Bench status (what works today)

Calibration is accurate to ≤0.1 % of full scale and curve counts are correct, visually confirmed,
on all of these:

| Family | Part | Figure | Axes | Curves |
|---|---|---|---|---|
| BJT | 2N5089 | hFE vs Ic (normalized) | log–log | 3/3 |
| BJT | 2N2222A | DC Current Gain | log–linear | 3/3 |
| BJT | 2N3904 | Pulsed Current Gain | log–linear | 3/3 |
| BJT | BC547 | DC Current Gain | log–log | 1/1 |
| JFET | 2N5457 | Transfer Id vs Vgs | linear (neg X) | 1/1 |
| JFET | MPF4393 | Rds vs Vgs (per Idss) | linear | 6/6 |

All six datasheets used so far are onsemi. **Cross-vendor (Nexperia, Toshiba, Diodes, Vishay) is
untested** — their PDFs may lay out captions, labels and gridlines differently.

## Not perfect yet

### 1. Region bleed: a neighbouring plot's curves get picked up
When two figures sit side by side or stacked in the same caption row, `_figure_region` can include
part of the adjacent plot, so its curves are extracted too.
- Seen on: **2N5089 Fig 11** (grabbed the f_T plot's two black curves next to the capacitance
  curves) and **2N2222A Fig 1** (the V_BE(sat) plot to its right bled in).
- Impact: extra curves in the result that do not belong to the requested figure. The curve you
  asked for is still extracted correctly; the output just has companions.
- Likely cause: the region is bounded by caption geometry only, not by the plot's own frame.
- Possible fix: after delimiting by caption, detect the plot's axis frame (the long L of gridlines)
  and clip to it.

### 2. Figure index vs caption mismatch — mostly fixed
`list_figures` used to capture any "Figure N" anywhere in a line, so body-text mentions
("Figure 10 shows the relationship...") and cross-references ("Rise Time (See Figure 2)") became
false figures and duplicates. On the MPF4393 that produced a fake "Figure 10" and duplicate Fig 2/4,
and a request for the real figure landed on the wrong region.
- **Fix:** `_FIG_RE` is now anchored to the start of a line and requires the caption shape
  ("Figure N." / "Figure N:"), with guards rejecting "See Figure N" and running-text sentences
  ("Figure N shows/is/gives..."); de-duplication is by figure number across the whole document.
  Result on the MPF4393: 10 clean captions, the real "Figure 10. Effect of IDSS..." is found, and
  `extract_curve(10)` returns its 2 curves.
- **Residual risk:** a datasheet whose captions do not use the "Figure N." form (e.g. "Fig. N" or a
  number with no separator) would still be missed. Not seen on the datasheets tested so far.
- Related: `extract_curve` now returns `has_curves: true/false`, so a figure that calibrates but
  holds no vector curve is reported honestly instead of a misleading `found: true` with empty curves.

### 3. Far-right tail of a curve truncated
The steep drop-off at the high end of a curve can be cut short.
- Seen on: **BC547 Fig 3** (the roll-off past ~200 mA was dropped) and earlier on **2N5089 Fig 12**
  (only the right half of a rise-then-fall curve was traced).
- Impact: the extracted series stops before the real curve ends; a measurement near the top of the
  range could fall outside the extracted data.
- Likely cause: `_split_segments` / `_is_smooth_curve` treat the sharp bend or a pen lift at the
  tail as a new/!smooth segment and drop it.
- Possible fix: allow a short trailing segment to re-join the main curve when it continues from the
  curve's own endpoint.

### 4. Mis-placed axis labels are excluded, not corrected
Some labels are printed a few px off the gridline they mark (onsemi's `0.05`, `0.5`, `5.0` on a log
decade). The robust fit drops them so they do not tilt the calibration, which is correct, but it
means those specific ticks are not used. Not a defect in the result — noted so a future reader does
not "fix" the robust fit and reintroduce the tilt.

## Error-metric caveat (bench harness, not the library)
On a linear axis that crosses 0 (e.g. the JFET transfer axis 0 → −1.2 V), a per-tick relative
error `(pred−v)/v` blows up near the 0 tick. The bench reports error as a % of the axis full-scale
span instead. This only affects how the bench scores calibration, not the extracted values.

## Out of scope by design (won't fix here)
- **Scanned/raster datasheets — decided NOT to build a raster path.** `extract_curve` reads vector
  drawings (PyMuPDF `get_drawings`). When a figure's curve is stored as a bitmap image instead, there
  is nothing vector to read, so the curve cannot be digitised. Surveyed state (this is rare):
  of ~17 datasheets tested, only **2** had raster curves — **1N5817 (MCC, both the public "1N5817TR"
  and the private copy): curves are 511×230/210 px images on page 2, `list_figures` finds 0 figures**;
  and **MPSA13 (onsemi, a Darlington — not a plain BJT the tester screens anyway)**. Everything from
  onsemi, Nexperia, TI, Diodes Inc tested so far is vector. Rough rule: **MCC parts tend to be raster;
  the major semi vendors are vector.** Because it is rare AND already handled gracefully (see next
  point), a numpy/Pillow raster-digitiser is deliberately **not** built.
- **Graceful fallback when raster (or no vector curve):** `extract_curve` returns `has_curves: false`
  (added so a stale `found: true` can no longer mislead). The skills then fall back to `render_figure`
  + reading the value off the figure by eye. No crash, just a manual read. This is why the raster path
  is not worth building.
- Note: a datasheet can be *vector* yet still return 0 figures if its captions don't use the
  "Figure N." form `list_figures` matches (seen on `2N5088-D-2N5089.pdf`). That is a caption-format
  limitation (see limitation #2), not raster — the curves are vector and would extract if found.
- Unlabelled curves: when a figure has several curves (temperatures, Idss classes), the extractor
  returns them largest-first but cannot say which is which — the caller maps them via the legend.
- Proving authenticity. Placing a reading on a TYPICAL manufacturer curve is an indicator, never a
  proof; this is inherent and stated with every result.

## Fixed (2026-11, pedal-parts survey)

Each fix has a unit test in `test_datasheet_pdf_fixes.py`; the 16 previously mapped figures were
re-extracted before and after and are unchanged (2N2222A Fig 3 moves its 500 mA end by 0.1 %,
because its `1.0 k` X label is now read as 1000).

- **Negative log axis** (PNP, onsemi BC557C Fig 1: Ic -0.2 ... -200 mA): the log fit used to need
  all-positive ticks, so the axis fell back to linear. It now fits log of the magnitude and keeps
  the sign.
- **SI suffix on tick labels** (MPSA13 Fig 8: `2.0 k` ... `200 k`): words with letters were
  dropped, so the labels read 1000x too small and the two widest labels were missed. A trailing
  `k`/`M` (attached or as the next word) now multiplies the value.
- **Several curves in one path with a U-turn** (MPSA13 Fig 8: 125 C drawn right-to-left, a short
  vertical pen step, then 25 C left-to-right): `_split_segments` now also cuts at a near-vertical
  jump where the x direction reverses, and a path that fails the smoothness test as a whole is
  split first and its smooth pieces kept.
- **Duplicate figure number** (onsemi BC237/BC239C: an empty `Figure 1.` placeholder under the
  table, then the real `Figure 1. Normalized DC Current Gain`): `list_figures` keeps, per number,
  the first caption that has a title.
- **Graphs with no "Figure N" caption** (Fairchild layout, 2N4125: the bold title sits above the
  plot). On a page with no captioned figure, `list_figures` now finds each plot frame and the bold
  title just above it, numbers these graphs after the captioned ones in document order, and gives
  them their own crop (`region`, `captioned: false`). Pages with "Figure N" captions are not
  scanned, so captioned datasheets list exactly the same figures as before (checked on 31 PDFs).
- **Y tick labels grouped by their right edge** (they are right-aligned against the axis). Grouping by
  centre split `50` from `100`...`250` (2N4125) and dropped end ticks elsewhere. On captioned
  datasheets this adds the missing end ticks: 2N2222A, 2N3904, BC550, MPF4393 now calibrate on their
  full Y axis (values move by up to ~1 %, BC550's curve now runs to 300 mA, MPF4393's VGS(off) curve
  gains its low end), and BC183 Fig 1 now yields 2 of its 3 curves instead of none.
- **A rotated axis title's "-" is no longer read as a minus sign** on the tick next to it
  (`hFE - TYPICAL ...` turned 2N4125's bottom tick `50` into -50).
