---
name: check-bjt-consistency
description: Check whether a bipolar transistor (BJT, NPN or PNP) measured on the FNIRSI LCR-P1 is consistent with the datasheet of the part number the user expects. Use when the user asks if a transistor (e.g. 2N2222, 2N5089, BC547) is genuine, consistent, fake, or out of spec. Reads the measurement from the lcr-p1 MCP server and compares hFE / Ube against the datasheet at the tester's bias. BJT only.
---

# Check BJT Consistency

Checks whether a bipolar transistor (BJT: NPN or PNP) measured on the FNIRSI LCR-P1 is **consistent**
with the datasheet of the part number the user believes they have. It does NOT prove authenticity:
the FNIRSI measures at a single bias point, so this only flags values **incoherent** with the part's
specifications under the FNIRSI's own test conditions.

This skill covers **BJT only**. Other types (diode, JFET, MOSFET, resistor, capacitor, inductor,
thyristor, Zener) have different benches and datasheet parameters; do not judge them here. The shared
bench facts live in the `component-conformance` steering and in `FNIRSI/serial-patch/docs/test-bench-*.md`.

## Inputs

- **part_number** (required): the manufacturer part number the user expects, e.g. "2N2222A", "2N5089".
- **measurement_id** (optional): id of a stored measurement from the `lcr-p1` MCP server. If omitted, use the latest, or ask the user to run a test.
- **datasheet_dir** (optional, default `datasheets`): repo folder where the user drops datasheet PDFs. Not shipped with the project.

If `part_number` is missing, You MUST ask for it before doing anything else.

## Procedure

### 1. Obtain the measurement
- You MUST read the measurement through the `lcr-p1` MCP server. Do NOT read the serial port or `measurements.csv` directly, because the MCP server owns the port and holds the parsed history.
- If `measurement_id` is given, You MUST call `list_measurements` and select that id.
- Otherwise You MUST call `show_last_measurement`. If none exists or the latest is not a transistor, ask the user to insert the part and press TEST, then call `show_last_measurement` again (the server logs continuously; no waiting). You SHOULD check `age_s` so the record is the part just tested, not a previous one.
- You MUST confirm `type` is `Transistor(NPN)` or `Transistor(PNP)`. If it is anything else (including `Unknown/No Component`), stop and report the measured type, because this skill judges BJTs only.
- You MUST record `type`, `pins`, `hFE`, `Ube` (base-emitter voltage, mV) and `Ie` (labelled Ie but it is the collector current). Keep the numeric values exactly as returned.

### 2. Confirm the type matches
- You MUST determine the expected polarity of `part_number` (NPN or PNP) from knowledge or the datasheet.
- If expected and measured polarity differ (e.g. "2N2907" is PNP but the tester shows NPN), You MUST report a **strong inconsistency** and still finish the report; wrong polarity is the clearest sign of a wrong or mislabelled part.
- You MUST NOT treat the pin order (`B2 C3 E1`) as an inconsistency, because the FNIRSI numbers pins by socket hole, not package order.

### 3. Obtain the datasheet spec
Get the expected hFE/VBE numbers from a datasheet, in this order; stop at the first that yields them:
- **datasheets.md MCP `get_unified_datasheet`** (part_number) — the structured spec with its test conditions. This is the default source. If the part is not found, or the field you need is missing, go on.
- **Local PDF in `datasheet_dir`** — search for a file whose name contains the part number (case-insensitive; also try the base number, e.g. "2N2222" for "2N2222A", and sibling numbers on the same datasheet, e.g. "2N5088" for "2N5089"). For a PDF, extract its text with a `uv run --with pymupdf` script; if a `.txt`/`.md` extract sits next to it You MAY read that for speed. `datasheets.md` `get_pdf_datasheet` can supply the PDF link. Do NOT fetch a PDF with `web_fetch` — it cannot read PDFs.
- **If none yields the spec**, You MUST do both, then stop and wait: (1) web-search the official manufacturer datasheet URL(s) and show them; (2) ask the user to download it and drop it into `datasheet_dir`, giving the exact path, noting downloads are blocked and datasheets are not shipped.
- You MUST NOT invent datasheet values, because a fabricated range gives a false verdict. Every range traces to datasheet text actually read (name the source), or is labelled "general knowledge, unverified".

### 4. Extract the expected parameters at FNIRSI conditions
- You MUST extract, with their test conditions: DC current gain **hFE** (min/max at each Ic/Vce), the **VBE(on)** limit, and the absolute-max Ic and Vce for a sanity check.
- You MUST note the Ic of each hFE spec, because the FNIRSI reads hFE at ~2 mA (rail 4.94 V, base via 470 kΩ, collector via 712 Ω), often different from the datasheet Ic.
- If hFE is given at several Ic, pick the range whose Ic is closest to ~2 mA. If the closest is 1 mA, use it but expect the reading slightly lower, because hFE falls as Ic rises past a few mA.
- You MUST NOT compare the FNIRSI hFE to a datasheet hFE at a very different current (e.g. 150 mA) as if conditions matched, because that would wrongly flag a good part.

### 4b. Plot the reading on the hFE vs I_C curve ("carnet de santé")
After the number check, when a **vector-PDF** datasheet with an **hFE vs I_C** figure is available,
You MUST produce the overlay plot: the datasheet figure with the measured point drawn on it as a red
crosshair. The user reads it at a glance: dot among the datasheet curves = consistent, dot clearly
off = suspect. Skip this step only when there is no local PDF, the PDF is scanned (raster), or it has
no hFE-vs-Ic figure; say which in the report. The plot augments the number check; it never replaces it.

1. **Find the figure.** Call `datasheet-explorer` `list_figures(pdf_path)` with the local PDF from
   step 3 (an absolute path). Pick the caption that names DC current gain / hFE (e.g. "Figure 8. DC
   Current Gain"). Beware a caption that only cross-references another figure ("See Figure N").
2. **Confirm the axes.** Call `extract_curve(pdf_path, number)`. You MUST check `found` is true,
   `curves` is not empty, and `axes.x.kind` / `axes.y.kind` are set; if not, the figure cannot be
   calibrated, so skip the plot and say so. Curves come back unlabelled, largest first: map them to
   the legend (usually temperatures; for three temperature curves the 25 °C one is the middle one)
   by looking at `render_figure` if unsure. The x unit of BJT hFE figures is mA; if the axis label
   says A, convert the measured Ic accordingly.
3. **Compute the point.** X = the measured collector current in mA (the `Ie` field, which is the
   collector current at the tester's bias, ~2 mA). Y depends on the figure's Y axis, which You MUST
   read from its axis label (and `render_figure`):
   - **Absolute** (Y in gain units, e.g. 100…1000): `Y = measured hFE`.
   - **Normalized** (Y a multiplier around 1, label says "NORMALIZED"): the curve is only the
     *shape* of a typical part, so You MUST scale the reading by a datasheet hFE spec:
     `Y = measured_hFE / reference_hFE × c25(I_ref)`, where `reference_hFE` is the datasheet's
     **minimum** hFE at current `I_ref` (pick the spec whose Ic is closest to the tester's ~2 mA),
     and `c25(I_ref)` is the 25 °C curve's value at `I_ref`, read from the `extract_curve` points.
     When `I_ref` is the figure's normalization point (where the 25 °C curve equals 1.0),
     `c25 = 1` and this reduces to `Y = measured_hFE / reference_hFE`. With this scaling, the
     25 °C curve traces "a part exactly at the datasheet minimum, following the typical shape".
     You MUST state in the report which spec was the reference and the c25 value used.
     You MUST NOT plot a normalized figure without a datasheet reference value.
4. **Draw.** Run the deterministic helper (from the repo root):
   ```
   uv run --no-project --with pymupdf --with pillow python .kiro/skills/check-bjt-consistency/scripts/plot_on_curve.py <pdf> <figure> --ic-ma <X> --y <Y> -o <out.png> --label "<part> #<id>"
   ```
   It rasterises the figure like `render_figure`, places the marker with the figure's own calibrated
   axes (log or linear per axis, ~1 % accuracy) and prints a JSON summary (`png`, `marker_px`,
   `axes`, `in_axis_range`). Write `<out.png>` to a scratch path whose file name starts with `_`
   (e.g. `%TEMP%\_hfe_<part>_<id>.png`). Exit code 1 means the figure was missing or not
   calibratable: skip the plot and say so. If `in_axis_range` is false, the point is outside the
   plotted range; say so instead of reading a position.
5. **Show it.** A script or MCP result is NOT displayed in the chat. You MUST show the PNG with your
   own `create_artifact` tool (an image artifact of the file) and embed it inline. Show it once per
   check; do not redraw while discussing the same measurement.
6. **Read it.** Judge the dot against the curve for the room temperature (25 °C):
   - on or near the 25 °C curve, or above it within the curves' spread → **consistent**;
   - somewhat below the 25 °C curve while the number check is borderline → **borderline-consistent**;
   - far from every curve (e.g. a fraction of the 25 °C value) → **inconsistent / suspect**.
   The picture and the number check are reported together. If they disagree, You MUST say so and
   explain why (the curve is a TYPICAL part; the FNIRSI is uncalibrated and reads at ~2 mA); do not
   silently drop either.
- The curve is the manufacturer's **TYPICAL** part: placing the reading on it is an indicator of the
  gain-vs-current trend, never a proof of authenticity. Keep the same limitation as the number check.

### 5. Compare and judge
- Judge **type/polarity** first; a mismatch is a strong inconsistency on its own.
- Judge **hFE** against the nearest-Ic range, widened for two reasons you MUST state: (a) the FNIRSI tests at ~2 mA, (b) it is not calibrated. A value up to ~10% below the datasheet minimum is **borderline-consistent**, not inconsistent, and you MUST explain why. A value far outside the range (a fraction of the minimum, or several times the maximum) is **inconsistent**.
- Judge **Ube** as a silicon-junction check: a healthy silicon BJT at a few mA reads ~0.6–0.7 V. Flag a Ube far outside ~0.55–0.75 V; note VBE(on) in datasheets is usually an upper limit at higher Ic.
- You MUST NOT use **Ie** as an independent criterion, because it just tracks hFE×Ib; mention it only as context.
- When step 4b produced a plot, include its reading (dot in the pack vs off it) in the judgement.
- Classify overall as **consistent**, **borderline-consistent**, or **inconsistent**.

### 6. Report
- You MUST show, per judged parameter: the measured value (with the FNIRSI condition), the datasheet expectation (with its condition), and a per-parameter judgement.
- You MUST state the overall verdict and the reasoning behind every borderline/inconsistent call, naming the condition difference.
- You MUST include the limitation plainly: the FNIRSI tests at a single low-current bias, so "consistent" means not obviously wrong, NOT proven genuine; proof needs multi-point curve tracing or decapping.
- You MUST cite the datasheet source (filename and manufacturer), or say the comparison used unverified general knowledge.
- When step 4b ran, You MUST show the overlay plot (via `create_artifact`) next to the verdict, with one line saying where the dot sits relative to the curves and which Y formula / reference was used.
- You MAY offer a component card (via the `lcr-p1` `draw_measurement` tool, shown with your artifact tool), but You MUST NOT replace the textual verdict with it.

## Worked examples

- **High-gain NPN, borderline low** — 2N5089, tester shows hFE 439, Ube 648 mV. Datasheet: hFE ≥ 450 at Ic = 1 mA. The FNIRSI reads at ~2.4 mA where gain is lower, so 439 (~2% below the 1 mA minimum) is **borderline-consistent**; polarity and Ube consistent. State the single-bias limitation.
- **Normalized plot** — 2N5089 (`datasheets/2N5089.pdf`, Figure 8 "DC Current Gain", hFE normalized, log–log, curves at 125 / 25 / −55 °C; the 25 °C curve is 1.0 at 0.1 mA, 1.76 at 1 mA, 2.16 at 2.4 mA). Reference: hFE ≥ 450 at 1 mA, so for hFE 440 at Ic 2.4 mA, `Y = 440 / 450 × 1.76 ≈ 1.72`. The dot sits about 20 % below the 25 °C curve and above the −55 °C curve: low in the pack, which matches the borderline-low number check. Report both.
- **Wrong polarity** — user says "2N2907" (PNP) but the tester shows NPN: **strong inconsistency**, part is mislabelled or wrong.
- **Datasheet missing** — "BC550C": no local file, so search and present the official URL, ask the user to drop it in `datasheets/`, and wait. Do not guess the hFE range.

## Troubleshooting

- **"Unknown/No Component"**: bad contact. Ask the user to reseat the transistor (three legs in three different holes), press the clamp down firmly, and retest.
- **Stale measurement**: `show_last_measurement` returns the latest stored record. If `age_s` is large, ask the user to press TEST and call it again, so you read the fresh measurement.
- **Normal Ube but very low hFE**: can mean a lower-grade or different die rebadged as the named part. Report inconsistent, but remind the user it is an indicator, not proof.
- **Datasheet hFE only at a high current (e.g. 150 mA)**: not directly comparable to the ~2 mA reading. Use the lowest-Ic range and widen tolerance, and say the conditions differ.
