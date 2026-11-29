---
name: check-jfet-consistency
description: Check whether a junction FET (JFET, N- or P-channel) measured on the FNIRSI LCR-P1 is consistent with the datasheet of the part number the user expects. Use when the user asks if a JFET (e.g. J201, 2N5457, MPF4393, 2N5458, BF245) is genuine, consistent, fake, or out of spec. Reads the measurement from the lcr-p1 MCP server and compares Idss (corrected for the tester's ÷10 display bug) and |VGS(off)| against the datasheet at the tester's bias. JFET only.
---
# Check JFET Consistency
Checks whether a junction FET (JFET: N- or P-channel) measured on the FNIRSI LCR-P1 is **consistent**
with the datasheet of the part number the user believes they have. It does NOT prove authenticity:
the FNIRSI measures at a single low-voltage bias, so this only flags values **incoherent** with the
part's specifications under the FNIRSI's own test conditions.
This skill covers **JFET only**. Other types (BJT, diode, MOSFET, resistor, capacitor, inductor,
thyristor, Zener) have different benches and datasheet parameters; do not judge them here (BJT:
skill `check-bjt-consistency`). The shared bench facts live in the `component-conformance` steering
and in `lcr-p1-mcp/docs/test-bench-fet-thyristor.md` §5.
## Inputs
- **part_number** (required): the manufacturer part number the user expects, e.g. "MPF4393", "J201", "2N5457".
- **measurement_id** (optional): id of a stored measurement from the `lcr-p1` MCP server. If omitted, use the latest, or ask the user to run a test.
- **datasheet_dir** (optional, default `datasheets`): repo folder where the user drops datasheet PDFs. Not shipped with the project.
If `part_number` is missing, You MUST ask for it before doing anything else.
## What the FNIRSI gives for a JFET (read before judging)
The screen title is `Field-Effect Tube(N-jEFT)` or `Field-Effect Tube(P-JEFT)` (firmware spelling).
The fields arrive in this order: `Id`, `Vg`, `Id`, `Vg`, `Idss`.
| Field | Meaning | FNIRSI bias | Datasheet counterpart |
|---|---|---|---|
| 1st `Id`, 1st `Vg` | **Self-bias point**: drain current and −V_GS with the source through 712 Ω and the gate through 470 kΩ to the source's return rail | rail ~4.94 V, V_DS ≈ 4.94 V − V_S | none (tester-specific operating point) |
| 2nd `Id` | **Hard-coded 0** by the firmware. NOT a reading. Ignore it. | — | — |
| 2nd `Vg` | **Pinch-off estimate** = \|V_GS(off)\| read with the source through 470 kΩ, so I_D ≈ 2–10 µA | drain at rail (~5 V) | `VGS(off)` at V_DS = 15 V, I_D = 10 nA (or 1 nA) |
| `Idss` | Zero-gate drain current, square-law extrapolated from a point near V_GS = 0. **Shown ÷10 above 1 mA**: multiply by 10 | V_DS ≈ 5 V, V_GS ≈ 0 | `IDSS` at V_DS = 15 V, V_GS = 0 |
Quirks You MUST apply:
- **Idss ÷10 display bug**: when the displayed Idss is above 1 mA (unit `mA`), the real value is ten times the shown one (literal `Idss/10000.0f` in the display routine). A MPF4393 reading "1.87 mA" is really ~18.7 mA. Below 1 mA (unit `uA`) the shown value is the real one.
- **Sign of VGS(off)**: the tester shows a magnitude. For an N-JFET the true VGS(off) is negative; for a P-JFET it is positive. Compare magnitudes.
- **Lighter cutoff criterion**: the tester's pinch-off point is at a few µA, the datasheet's at 10 nA. For a square-law part the tester reads \|V_GS(off)\| low by about \|V_GS(off)\|·√(I/Idss), i.e. tens of mV. Small, but it biases the reading slightly toward the low side.
- **V_DS gap**: the tester works near 5 V, the datasheet at 15 V. In saturation Idss depends only weakly on V_DS, so the values are comparable but not identical (expect the tester slightly lower).
- **Uncalibrated scale**: Idss is computed with a 18.3 Ω firmware constant for the MCU pin resistance whose real value is unknown (UNRESOLVED in the bench doc); Idss scales directly with it. Add tolerance.
- **Pins** follow socket holes, never package order. You MUST NOT treat the pin order (`G 3 S 2 D 1`) as an inconsistency.
## Procedure
### 1. Obtain the measurement
- You MUST read the measurement through the `lcr-p1` MCP server. Do NOT read the serial port or `measurements.csv` directly, because the MCP server owns the port and holds the parsed history.
- If `measurement_id` is given, You MUST call `list_measurements` (e.g. `type_filter: "field-effect"`) and select that id.
- Otherwise You MUST call `show_last_measurement`. If none exists or the latest is not a JFET, ask the user to insert the part and press TEST, then call `show_last_measurement` again (the server logs continuously; no waiting). You SHOULD check `age_s` so the record is the part just tested.
- You MUST confirm `type` contains `JEFT`/`jEFT`/`JFET` (N or P). If it is anything else (including `Unknown/No Component`, a MOSFET, or a BJT), stop and report the measured type, because this skill judges JFETs only. A **depletion MOSFET** is shown on the same JFET screen; if the user declared a depletion MOSFET, stop.
- If the record carries `plausibility: {ok:false}`, or all values are 0, or the pins repeat a hole (e.g. `G 1 S 1 D 1`), the detection is not trustworthy: report the `reason`, ask the user to reseat the part, and do NOT run a verdict.
- You MUST read the record's `interpretation` block (roles `self-bias`, `pinch-off`, `idss`, each with a `datasheet` hint: symbol, FNIRSI bias, `artifact`, `condition_gap`). It already states the ÷10 correction and the condition gaps for this record.
- If the user has just stated the part number, You MUST record it with `lcr-p1` `set_part_number`.
### 2. Record the values
- You MUST record: `type` (N or P), `pins`, the self-bias `Id` and `Vg`, the pinch-off `Vg` (= \|V_GS(off)\|), and `Idss` **as displayed and as corrected** (×10 when the displayed value is above 1 mA). Keep the numbers exactly as returned; show the correction explicitly ("1.87 mA shown → 18.7 mA real").
- You SHOULD run the internal coherence check: a square-law JFET satisfies `Id_selfbias ≈ Idss_real · (1 − Vg_selfbias / |VGS(off)|)²`. Real JFETs follow an exponent of about 2.0–2.3 and the tester's points are at different V_DS, so agreement within a factor of ~1.5 is normal. Only a gross mismatch (factor > 2, or self-bias Vg ≥ pinch-off Vg) is worth flagging, as a weak signal of a bad contact or a non-JFET part. Example, #11: 21 mA predicted vs 18.7 mA measured → coherent.
- You SHOULD suggest taking 2–3 readings: a healthy JFET is highly repeatable (MPF4393: Idss 1.87/1.88/1.88 shown, pinch-off 1.77/1.78/1.78 V). An unstable reading is itself a weak signal.
### 3. Confirm the type matches
- You MUST determine the expected channel of `part_number` (N or P) from the datasheet or knowledge (e.g. J201, 2N5457, MPF4393 are N-channel; J175, 2N5460 are P-channel).
- If the expected and measured channel differ, You MUST report a **strong inconsistency** and still finish the report; wrong polarity is the clearest sign of a wrong or mislabelled part.
### 4. Obtain the datasheet spec
Get IDSS and VGS(off) (min/max with conditions) from a datasheet, in this order; stop at the first that yields them:
- **datasheets.md MCP `get_unified_datasheet`** (`part_number`, `section: "electrical_characteristics"`). For a JFET it returns rows such as `Current - Drain` (symbol `Idss`, min/max, unit `mAdc`) and `Voltage - Cutoff (Vgs off)` (symbol `VGS(off)`, min/max, unit `Vdc`). The rows do not carry the test conditions and are BETA LLM output (`review: unchecked`); You MUST take the conditions (V_DS, I_D) from the row's `source` excerpt or the PDF, and trust the PDF/markdown if they disagree. If the part is not found or a field is missing, go on.
- **Local PDF in `datasheet_dir`** — search for a file whose name contains the part number (case-insensitive; also try sibling numbers on the same datasheet, e.g. "MPF4391/4392" for "MPF4393", "2N5457/58/59", "J201/J202"). Extract its text with a `uv run --no-project --with pymupdf python` script (set `$env:PYTHONIOENCODING="utf-8"`; onsemi PDFs use U+2212 minus signs). If a `.txt`/`.md` extract sits next to it You MAY read that. `datasheets.md` `get_pdf_datasheet` can supply the PDF link. Do NOT fetch a PDF with `web_fetch` — it cannot read PDFs.
- **If none yields the spec**, You MUST do both, then stop and wait: (1) web-search the official manufacturer datasheet URL(s) and show them; (2) ask the user to download it and drop it into `datasheet_dir`, giving the exact path, noting downloads are blocked and datasheets are not shipped.
- You MUST NOT invent datasheet values, because a fabricated range gives a false verdict. Every range traces to datasheet text actually read (name the source), or is labelled "general knowledge, unverified".
- **Part families on one datasheet**: JFET datasheets often list several grades in one table, with the columns interleaved in the extracted text (e.g. `MPF4392 | MPF4393 | VGS | −2.0 | −0.5 | … | −5.0 | −3.0` means MPF4392 −2.0…−5.0 V and MPF4393 −0.5…−3.0 V). You MUST pick the column of the declared part and say which one you used. A reading that fits a sibling grade but not the declared one is worth stating ("in the MPF4392 range, not MPF4393's").
### 5. Number check
- **Idss**: compare the **corrected** Idss to the datasheet IDSS min–max. State the gaps: tester at V_DS ≈ 5 V vs datasheet 15 V (tester slightly lower), uncalibrated pin-resistance constant. A value within ~10 % outside a limit is **borderline-consistent**; a value several times off (or a factor of 10, which usually means the ÷10 correction was forgotten — recheck it) is **inconsistent**.
- **\|VGS(off)\|**: compare the pinch-off `Vg` to the datasheet \|VGS(off)\| min–max (magnitudes). State the gap: tester cutoff at a few µA vs datasheet 10 nA, so the tester reads slightly lower in magnitude. Within ~10 % outside a limit → **borderline-consistent**; far outside → **inconsistent**.
- JFET spec ranges are wide (MPF4393: IDSS 5–30 mA, a 6:1 spread), so a pass on each parameter separately is weak evidence. Step 6 checks whether the two are coherent with each other.
- You MUST NOT judge the self-bias `Id`/`Vg` against a datasheet row: it is a tester-specific point with no datasheet counterpart. Use it only for the coherence check (step 2) and the transfer plot (step 6).
### 6. Curve check ("carnet de santé", optional)
When a **vector-PDF** datasheet has a figure relating the JFET's quantities, You SHOULD produce an
overlay plot. Skip it when there is no local PDF, the PDF is scanned (raster), or no suitable figure
exists; say which in the report. The plot augments the number check; it never replaces it.
1. **Find the figure.** Call `datasheet-explorer` `list_figures(pdf_path)` (absolute path). Two kinds are useful:
   - **Parameter vs IDSS** (best for conformance): e.g. MPF4393 "Figure 10. Effect of IDSS On Drain−Source…", VGS(off) and rds(on) vs IDSS. It ties \|VGS(off)\| to Idss across the whole spread; onsemi's Note 2 says most devices are within ±10 % of it.
   - **Transfer characteristic I_D vs V_GS**: e.g. 2N5457 "Figure 3. Common Source Transfer Characteristics" (negative V_GS axis, −1.2 → 0 V). It is ONE typical part (here Idss ≈ 1.05 mA, VGS(off) ≈ −1.2 V); a specimen with a different Idss legitimately sits elsewhere.
   Ignore entries that are cross-references ("Rise Time (See Figure 2)") or body text ("Figure 10 shows…"); if the only Figure 10 entry is body text, the MCP server runs stale code: say so and use the local library instead (see Troubleshooting).
2. **Confirm the axes and curves.** Call `extract_curve(pdf_path, number)`. Check `found`, `axes.x.kind`/`axes.y.kind`, and **`has_curves`**:
   - `has_curves: true` → map the unlabelled curves (largest first) to the legend, using `render_figure` if unsure. MPF4393 Fig 10 returns 2 curves: the one falling from ~68 at 10 mA is rds(on) (Ω, left axis), the one rising from ~11 at 10 mA is VGS(off) **in left-axis units** (right axis 0–10 V = left 0–100, so divide by 10: ~1.1 V at 10 mA).
   - `has_curves: false` (or `curves` empty) → the axes calibrate but no vector curve was found. You MUST NOT fail the check: call `render_figure`, show the PNG via `create_artifact`, and read the expected value by eye from the gridlines, saying "read by eye from the rendered figure" in the report.
   - `found: false` or no axis kind → the figure cannot be calibrated; skip the plot and say so.
3. **Compute the point(s)** in the figure's own units:
   - Parameter vs IDSS: `X = Idss_real (mA)`, `Y = |VGS(off)|` (V). Twin-axis figure: only the LEFT Y axis is calibrated, so pass the right→left factor as `--y-scale` (MPF4393 Fig 10: `--y-scale 10`).
   - Transfer I_D vs V_GS (N-channel, negative X axis): `(0, Idss_real)`, `(−Vg_selfbias, Id_selfbias)`, `(−|VGS(off)|, 0)`, all in V and mA. For a P-channel figure (positive V_GS axis) use the positive values. Check the X/Y units on the axis labels; convert if the axis is in A or µA.
4. **Draw.** Run the helper (from the repo root):
   ```
   uv run --no-project --with pymupdf --with pillow python .kiro/skills/check-jfet-consistency/scripts/plot_jfet_points.py <pdf> <figure> "--point=<X>,<Y>,<label>" [--point=...] [--y-scale <k>] -o <out.png>
   ```
   Use the `--point=` form (with `=`) because negative X values otherwise parse as options. It places each marker with the figure's calibrated axes (same method as the BJT `plot_on_curve.py`, which plots one point and is not used here), and prints JSON (`png`, `points[*].marker_px`, `points[*].in_axis_range`). Write `<out.png>` to a scratch path whose file name starts with `_` (e.g. `$env:TEMP\_jfet_<part>_<id>.png`). Exit code 1 means the figure was missing or not calibratable: skip the plot and say so. If `in_axis_range` is false for a point, say it is outside the plotted range instead of reading a position.
5. **Show it.** A script or MCP result is NOT displayed in the chat. You MUST show the PNG with your own `create_artifact` tool (an image artifact of the file) and embed it inline. Show it once per check.
6. **Read it.**
   - Parameter vs IDSS: compare the plotted \|VGS(off)\| with the curve's value at the same Idss (from the `extract_curve` points, ÷ the y-scale). Within ~±10 % (the manufacturer's stated spread) plus the tester's small low-side bias → **consistent**; up to ~25 % off → **borderline-consistent**; far off (e.g. half or double) → **inconsistent / suspect**: the part passes each spec alone but its Idss and VGS(off) do not belong together for this die.
   - Transfer curve: judge the **shape**, not the position. The three markers should trace a smooth square-law-like curve from pinch-off to Idss. Sitting off the typical curve is expected when the specimen's Idss differs from the typical part's; it is not a fault by itself.
   If the picture and the number check disagree, You MUST say so and explain why (the curve is a TYPICAL part; the FNIRSI is uncalibrated and works at ~5 V and µA-level cutoff); do not silently drop either.
- The curve is the manufacturer's **TYPICAL** part: placing the reading on it is an indicator, never a proof of authenticity.
### 7. Compare and judge
- Judge **channel type** first; a mismatch is a strong inconsistency on its own.
- Judge **Idss** (corrected) and **\|VGS(off)\|** per step 5, naming each condition gap.
- Include the coherence check (step 2) and, when produced, the plot reading (step 6).
- Classify overall as **consistent**, **borderline-consistent** (minor deviation fully explained by test-condition difference or tester tolerance), or **inconsistent** (a value that cannot be reconciled).
### 8. Report
- You MUST show, per judged parameter: the measured value (with the FNIRSI condition, and for Idss both the displayed and corrected value), the datasheet expectation (with its condition and the column used), and a per-parameter judgement.
- You MUST state the overall verdict and the reasoning behind every borderline/inconsistent call, naming the condition difference.
- You MUST include the limitation plainly: the FNIRSI tests at a single low-voltage bias (~5 V rail, µA-level cutoff), so "consistent" means not obviously wrong, NOT proven genuine; proof needs multi-point curve tracing at the datasheet's V_DS, or decapping.
- You MUST cite the datasheet source (filename and manufacturer, or datasheets.md uuid), or say the comparison used unverified general knowledge.
- When step 6 ran, You MUST show the overlay plot (via `create_artifact`) next to the verdict, with one line saying where the marker sits relative to the curve and the y-scale used.
- You MAY offer a component card (via `lcr-p1` `draw_measurement`, shown with your artifact tool), but You MUST NOT replace the textual verdict with it.
## Worked examples
- **MPF4393, consistent** (measurement #11, `datasheets/MPF4393.pdf`, onsemi): N-jEFT, self-bias Id 1.81 mA / Vg 1.25 V, pinch-off Vg 1.77 V, Idss shown 1.87 mA → **18.7 mA real**. Datasheet MPF4393 column: IDSS 5.0–30 mA (V_DS = 15 V, V_GS = 0); VGS(off) −0.5 to −3.0 V (V_DS = 15 V, I_D = 10 nA). Both inside. Coherence: 18.7·(1 − 1.25/1.77)² ≈ 1.6 mA vs 1.81 mA measured (equivalently 21 mA Idss predicted from the self-bias point) → coherent. Figure 10 (`--point=18.7,1.77,... --y-scale 10`): the marker sits on the VGS(off) curve (~1.7–1.8 V at 18.7 mA). Verdict **consistent**, with the single-bias limitation.
- **Forgotten ÷10**: a MPF4393 reading "1.87 mA" judged as 1.87 mA would fail IDSS ≥ 5 mA. Always apply the correction first; a factor-10 miss is a reading error, not a fake.
- **Wrong grade**: declared MPF4393 but \|VGS(off)\| 4.2 V with Idss 45 mA: outside the MPF4393 column, inside MPF4392's (−2.0…−5.0 V, 25–75 mA) → **inconsistent** with MPF4393, likely a different grade.
- **Wrong channel**: declared J201 (N) but the tester shows P-JEFT → **strong inconsistency**.
- **Datasheet missing**: no local file and not in datasheets.md → search and present the official URL, ask the user to drop it in `datasheets/`, and wait. Do not guess the IDSS range.
## Troubleshooting
- **"Unknown/No Component"** or pins on one hole (`G 1 S 1 D 1`, all zeros): bad contact. Ask the user to reseat the JFET (three legs in three different holes), press the clamp down firmly, and retest.
- **Stale measurement**: if `age_s` is large, ask the user to press TEST and call `show_last_measurement` again.
- **Idss = 0 with a valid pinch-off**: the firmware's extrapolator returned 0 (overflow above ~60 mA or no convergence). Report that Idss could not be read; judge \|VGS(off)\| alone and say the check is partial.
- **`list_figures` shows "Figure 10 shows the relationship…" or `extract_curve` has no `has_curves` key**: the datasheet-explorer MCP server runs an older copy of `datasheet_pdf.py`. Ask the user to restart the MCP server (reconnect it in Kiro); meanwhile the plot helper above reads the up-to-date library directly from `datasheet-explorer/`.
- **Datasheet VGS(off) at I_D = 1 nA instead of 10 nA**: same direction of gap, slightly larger; keep the same tolerance.
