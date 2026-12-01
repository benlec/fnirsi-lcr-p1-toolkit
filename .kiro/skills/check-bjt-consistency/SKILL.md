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
bench facts live in the `component-conformance` steering and in `lcr-p1-mcp/docs/test-bench-*.md`.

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
- **1. Local PDF in `datasheet_dir`**: search for a file whose name contains the part number (case-insensitive; also try the base number, e.g. "2N2222" for "2N2222A", and sibling numbers on the same datasheet, e.g. "2N5088" for "2N5089"). If a `.txt` extract sits next to the PDF, read it. Otherwise extract the text and save it as that `.txt` (git-ignored) so the next check reads it: `uv run --no-project --with pymupdf python -c "import pymupdf,sys; p=sys.argv[1]; t='\n'.join(x.get_text() for x in pymupdf.open(p)).replace('\u2212','-'); open(p.rsplit('.',1)[0]+'.txt','w',encoding='utf-8').write(t)" <pdf>`. Read the whole electrical-characteristics table, not one keyword: a row's label can differ from its symbol (MPF4393's VGS(off) row reads "Gate Source Voltage … VGS"), and a table covering several grades interleaves their columns. Do NOT fetch a PDF with `web_fetch`; it cannot read PDFs.
- **2. datasheets.md by part number**: `get_unified_datasheet(part_number=..., section="electrical_characteristics", fields="min,typ,max,unit,source")`. `source` carries the excerpt with the test conditions (`_source` only carries an id). Rows are BETA LLM output (`review: unchecked`): You MUST take the test conditions from the excerpt or the PDF, and trust the PDF if they disagree. If the part is found but hFE or VBE is missing, go on to step 4.
- **3. datasheets.md fallback, only when step 2 returns "No component found"**: `search_component(part_number)`. You MUST keep only hits whose `category` matches the family (it matches substrings, e.g. "J201" returns jumpers and resistors). Prefer a public record that has an `electrical_characteristics` section. A private hit is a clone of a public record, often without electrical rows: follow its `public_component_uuid` (from `list_library`) and query that uuid. A variant or sibling of the declared part is a substitute: You MUST name it as such in the verdict. Then `get_unified_datasheet(component_uuid=..., section="electrical_characteristics", fields="min,typ,max,unit,source")`, or `get_pdf_datasheet(component_uuid=...)` for the PDF. You MUST NOT call `search_component` before step 2: it shows the user's private clone instead of the public record and loses the specs.
- **3b. Import from DigiKey (automatic, no confirmation)**: when step 3 finds no catalogue record but `search_component` returns a `digikey_components` hit for the part, call `add_to_library(part_number, manufacturer, datasheet_url)` with that hit (prefix `https:` when the URL starts with `//`). Prefer onsemi, then Central, Diotec last. Then `get_pdf_datasheet` gives the PDF at once, and `wait_for_extraction(private uuid, until="parameters")` (repeat while `extracting`) gives the electrical rows.  Prefer `batch_import(parts=[...], dry_run=true)` as the resolver: it finds distributor datasheets `search_component` misses and shows the quota cost (one unit per digitised datasheet, 100 public per month); check the resolved manufacturer and category before importing (false family matches exist). For a `defer` row, web-search a direct PDF link and use `batch_attach_datasheet`. If `get_pdf_datasheet` then returns 404, GET the distributor `datasheet_url` directly and check the file starts with `%PDF`. Full rules: `component-conformance` steering, step 3b.
- **3c. Wrong manufacturer's PDF for the curve** (BJT/JFET): if the PDF from steps 1–3 has no usable figure (no hFE-vs-Ic or transfer figure in `list_figures`, typical of Diotec), call `search_component(part_number, manufacturer="onsemi")`: adding `manufacturer` removes the catalogue's exact match, so DigiKey's onsemi hits come back. Import the hit (step 3b) and use its PDF for the curve check. Full rule: `component-conformance` steering, step 3c.
- **3d. Figure triage**: before exploring the PDF, read `get_md_datasheet(component_uuid)`: it lists every figure as `[Figure: <title> {id}]`. No graph in the list (only package/pinout pictures) means the datasheet has no curve: skip the curve check, say so, try step 3c. For a generic title, `get_figure_image(figure_id, component_uuid)` gives a PNG to look at, and that PNG is what to show ("read by eye") when the PDF is raster or uncaptioned. Full rule: `component-conformance` steering, step 3d.
- **4. If none yields the spec**, You MUST do both, then stop and wait: (1) web-search the official manufacturer datasheet URL(s) and show them; (2) ask the user to download it and drop it into `datasheet_dir`, giving the exact path, noting downloads are blocked and datasheets are not shipped.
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

0. **Read the PDF map first.** Run `uv run --no-project --with pymupdf python datasheet-explorer/pdf_map.py check <pdf>` (from the repo root). It looks for `<pdf name>.map.json` next to the PDF, then in `datasheets/`, and re-checks it against the PDF (SHA-256, captions, curve counts). If it prints `"ok": true`, read the map: it names the figure to use, what each curve is, its axis and scale factor. Then skip the figure search and the legend mapping below, but You MUST still call `extract_curve`: every number comes from the PDF on each check, never from the map. If it prints `"ok": false` (no map, or a map that does not match this PDF), explore the PDF as below and write the map at the end. For a BJT the map gives the hFE-vs-Ic figure, which curve is 25 °C, and whether the Y axis is normalized.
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
   `axes`, `in_axis_range`, and `points`). For several parts, use one `--point IC_MA,Y,COLOR,LABEL`
   per part instead of `--ic-ma/--y` (COLOR: green, red, blue, orange, purple, black; LABEL = the
   measurement id) and one `--legend COLOR,TEXT` per group (e.g. `--legend "green,Supplier A #31-33"`).
   `points` gives, for each cross, `curves_at_ic` (every curve's value at that Ic, named from the
   PDF map) and `ratio_to_25C` (Y / the 25 °C curve at that Ic). Use these numbers to judge; You
   MUST NOT call `extract_curve` or read the script's source just to get them.
   **A cross off the chart** (`plotted: false`, `off_chart` says which axis) is not drawn. You MUST say so:
   - gain (Y) above or below the chart, e.g. hFE 320 on a chart topping at 250: "Can't plot: gain 320 is above the chart's 250, far outside anything the datasheet shows for this part, a strong sign of a wrong part" (an indicator, not proof);
   - current (X) outside the chart, e.g. 2 mA on a chart starting at 5 mA: "Can't plot: the chart doesn't cover the tester's current; this says nothing about the part." The tester sets Ib (Ic = hFE × Ib), so an off-chart current is a limit of the chart, never evidence. Write `<out.png>` to a scratch path whose file name starts with `_`
   (e.g. `%TEMP%\_hfe_<part>_<id>.png`). Exit code 1 means the figure was missing or not
   calibratable: skip the plot and say so. If `in_axis_range` is false, the point is outside the
   plotted range; say so instead of reading a position.
5. **Write the PDF map** (only after exploring the PDF; not when step 0 found a valid map). Write `<pdf name>.map.json` next to the PDF, then run `uv run --no-project --with pymupdf python datasheet-explorer/pdf_map.py check <pdf>`; it MUST print `"ok": true`. Format and rules: `datasheets/README.md`, and `datasheets/MPF4393.map.json` as a worked example. The map is committed and shipped with the project (`datasheets/.gitignore` keeps `*.map.json`). Record the figure `number` and exact `caption` (as `list_figures` gives it), `page`, `use`, `has_curves`, `curve_count` (from `extract_curve`), the axes (`quantity`, `unit`, `kind`, `side`, `normalized`, `to_left_scale`), each curve's `order` (as `extract_curve` returns them, largest first), `meaning`, `axis` and `y_scale`, plus `pdf` (`file`, `sha256`, `get_it`) and figures you ruled out under `skip`. For a BJT: the hFE-vs-Ic figure, each curve's temperature as `meaning` ("25 °C"), and `y_axis.normalized` true or false.
   You MUST NOT put any spec value, any value read off a curve, or any verdict in a map: it records how to read the PDF, not what the part should measure (`pdf_map.py validate` rejects such keys).
6. **Show it.** A script or MCP result is NOT displayed in the chat. You MUST show the PNG with your
   own `create_artifact` tool (an image artifact of the file) and embed it inline. Show it once per
   check; do not redraw while discussing the same measurement.
7. **Read it.** Judge the dot against the curve for the room temperature (25 °C), using
   `ratio_to_25C` from step 4 (a typical part is 1.0; the curve is TYPICAL, so real parts spread):
   - about 0.7 to 1.3 → on or near the typical part → **consistent**;
   - about 0.5 to 0.7 with a borderline-low number check, or about 1.3 to 1.6 → **borderline-consistent**;
   - below about 0.5, or above about 1.6 → **inconsistent / suspect**.
   State the ratio in the report. These bands are a curve indicator only: the overall verdict follows
   step 5, which combines it with the number check.
   The picture and the number check are reported together. If they disagree, You MUST say so and
   explain why (the curve is a TYPICAL part; the FNIRSI is uncalibrated and reads at ~2 mA); do not
   silently drop either.
- The curve is the manufacturer's **TYPICAL** part: placing the reading on it is an indicator of the
  gain-vs-current trend, never a proof of authenticity. Keep the same limitation as the number check.

### 5. Compare and judge
- Judge **type/polarity** first; a mismatch is a strong inconsistency on its own.
- Judge **hFE** against the nearest-Ic range, widened for two reasons you MUST state: (a) the FNIRSI tests at ~2 mA, (b) it is not calibrated. A value up to ~10% below the datasheet minimum is **borderline-consistent**, not inconsistent, and you MUST explain why. A value far outside the range (a fraction of the minimum, or several times the maximum) is **inconsistent**.
- **hFE above the datasheet maximum** (decided 2026-12, so sessions agree): the tester's VCE is ~4 V (collector via 712 Ω from 4.94 V) against the 1–5 V of most datasheet rows, which raises gain only a few percent, and the tester is uncalibrated. So:
  - up to ~25 % above the maximum, for a single part with no other sign → **borderline-consistent** (name the VCE gap and the calibration);
  - more than ~25 % above the maximum → **inconsistent**;
  - up to ~25 % above, plus a second independent sign → **inconsistent**. Second signs: the curve ratio above ~1.3 (step 4b, `ratio_to_25C`), a Ube offset from a reference group of the same part (see "Compare groups"), or every part of a batch above the maximum.
  You MUST say which rule applied. Example: one 2N4125 at hFE 174 (16 % over 150) alone → borderline-consistent; three from one supplier at 175–200 with ratio 1.37–1.55 and Ube 35 mV below a reference group → inconsistent.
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

## Compare groups (several parts, e.g. two suppliers)

When the user names several measurements of one part number and groups them ("31–33 green, 34–36 red"):
1. Read only those ids: `list_measurements(type_filter=...)` with a `limit` just above the newest id range, and keep the named ids. Use each record's `note` to name the group if the user did not.
2. Find the datasheet and the PDF map once (step 3, step 4b step 0), and read the hFE row once.
3. Draw ONE figure: one `--point` per part, one colour per group, one `--legend` row per group (step 4b, step 4). Do not draw a card per part.
4. Report a table per part (hFE, Ic, Ube, `ratio_to_25C`, number-check result) and, per group, the mean and the spread (max − min) of hFE and Ube.
5. **Ube as a die signature:** at the tester's ~1–2 mA, parts of one die type agree within ~10 mV. Correct for current before comparing groups: Ube rises ~60 mV per decade of Ic (~18 mV for 2×). A group offset well beyond that, in the direction opposite to its current difference (higher Ic but lower Ube), points to a different die. Say it is an indicator.
6. Judge each group with step 5 (the "above the maximum" rule counts the batch and the Ube offset as second signs). A tight group (hFE spread under ~10 %) that matches the datasheet is the best evidence the tester can give.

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
