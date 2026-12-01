---
name: check-diode-consistency
description: Check whether a diode (rectifier, signal, Schottky or germanium) measured on the FNIRSI LCR-P1 is consistent with the datasheet / expected type of the part number the user expects, with special emphasis on spotting fake germanium diodes. Use when the user asks if a diode (e.g. 1N34A, 1N60, OA91, 1N4148, 1N4001, 1N5817, BAT85) is genuine, real germanium, fake, relabelled, or out of spec. Reads the measurement from the lcr-p1 MCP server and compares Vf and reverse leakage Ir (corrected for the tester's ÷10 display) against the expected type at the tester's bias. Diode only, not Zener.
---

# Check Diode Consistency

Checks whether a diode measured on the FNIRSI LCR-P1 is **consistent** with the part number the user
believes they have: its family (germanium, silicon PN, Schottky) and, when needed, its datasheet
numbers. It does NOT prove authenticity: the FNIRSI measures at a single forward current (~6 mA) and a
single reverse voltage (~4.7 V), so this only flags values **incoherent** with the part under the
FNIRSI's own test conditions.

The main reason this skill exists is **fake germanium diodes** (1N34A, 1N60, OA-series, D9x), prized in
guitar amps and pedals, hard to source, and often a silicon or Schottky diode relabelled. Germanium has
a distinct signature on this tester (low Vf **and** clear leakage), described in step 5.

This skill covers **single diodes only**: rectifier, signal, Schottky, germanium. It does NOT judge a
Zener (`Voltage Regulator Diode` screen, Vext), a two-diode screen, an LED, or any other type (BJT:
skill `check-bjt-consistency`; JFET: `check-jfet-consistency`). The bench facts live in the
`component-conformance` steering and in `lcr-p1-mcp/docs/test-bench-diodes.md` (§1 Vf, §1.6
germanium, §2 Ir, §3 Cap).

This is a **number-check** family (see `datasheet-explorer/docs/extraction-logic.md`). You MUST NOT
use `datasheet-explorer` / `extract_curve` here. A V_F vs I_F curve would only matter if the datasheet
gave Vf at a current far from ~6 mA; mention that as a theoretical option at most, and do the number
check.

## Inputs

- **part_number** (required): the part the user expects, e.g. "1N34A", "1N60", "1N4148", "1N5817".
- **measurement_id** (optional): id of a stored measurement from the `lcr-p1` MCP server. If omitted, use the latest, or ask the user to run a test.
- **datasheet_dir** (optional, default `datasheets`): repo folder where the user drops datasheet PDFs. Not shipped with the project.

If `part_number` is missing, You MUST ask for it before doing anything else.

## What the FNIRSI gives for a diode (read before judging)

The screen title is `Diode`. The record carries two pins and three fields.

| Field | Meaning | FNIRSI bias | Use in this check |
|---|---|---|---|
| `Vf` (mV) | Forward voltage | Vcc 4.94 V → 32 Ω → DUT → 712 Ω → GND, so I_F = (4.94 V − Vf)/744 Ω ≈ **5.8–6.3 mA** | Primary: places the junction in its family |
| `Ir` (nA) | Reverse leakage | 4.94 V → 32 Ω → cathode, anode → 470 kΩ → GND, V_R ≈ 4.94 V − U ≈ 4.6–4.9 V | Primary for germanium; **shown ÷10** (see below) |
| `Cap` (pF) | **Not junction capacitance.** A forward-pulse / forward-recovery artefact fitted by the ESR formula | 6 µs forward step of ~5.8 mA | Weak, unreliable signal — do not rely on it (see note) |

Quirks You MUST apply:

- **Ir ÷10 display**: the screen shows one tenth of the physical reverse current (`Ir_shown = U_mV / 4.7`, while the physical current is `U / 470 kΩ`). So **`Ir_physical = 10 × Ir_shown`**: "64 nA" on screen is ~640 nA ≈ 0.64 µA physical. You MUST state both values every time you use Ir ("64 nA shown → ~0.64 µA physical"). Whether the ×0.1 is intended is UNRESOLVED in the bench doc §2.2; the verdict thresholds below are set so that the decision does not depend on it.
- **Ir resolution floor**: below ~1 mV across 470 kΩ (~2 nA physical, ~0.2 nA shown) the routine returns 0. `Ir 0` means "below ~2 nA physical", i.e. near-zero leakage.
- **Ir ceiling**: the anode node cannot exceed Vcc, so the shown value saturates near **~1050 nA shown** (≈ 10 µA physical, with V_R collapsing toward 0). A reading at that ceiling is a lower bound, not a number. For a declared silicon or Schottky part it is suspect (damaged / leaky / bad contact): retest. For a declared germanium part it means "leakage at least ~10 µA physical": it supports germanium (germanium leaks a lot) but cannot be quantified, and a damaged part looks the same.
- **Cap is an artefact** (bench doc §3.2): a 1N5817 (C_j ≈ 110 pF at 4 V) reads 5 pF. You MUST NOT identify a part from `Cap` or compare it to a datasheet C_j. The field rule says "one sometimes observes" more capacitance on a fake and little/none on a real germanium, but on real hardware it did NOT separate them: a known-good 1N34A read 5 pF while two fakes read 8 pF (a 3 pF spread = noise). So **`Cap` does not discriminate reliably — Vf and Ir do.** Treat a non-zero `Cap` as, at most, a faint hint that only ever corroborates a verdict already made on Vf and leakage; it MUST never move a verdict on its own.
- **Pins** follow socket holes. The serial order is cathode first, then anode (bench doc §8, confirmed on hardware; steering `fnirsi-lcr-p1-mcp-reader.md`). You MUST NOT treat the pin order (`3 1` or `1 3`) as an inconsistency either way.

## Procedure

### 1. Obtain the measurement

- You MUST read the measurement through the `lcr-p1` MCP server. Do NOT read the serial port or `measurements.csv` directly, because the MCP server owns the port and holds the parsed history.
- If `measurement_id` is given, You MUST call `list_measurements` (e.g. `type_filter: "diode"`) and select that id. Note the filter also matches `Voltage Regulator Diode` (Zener) and two-diode screens; check the type of the selected record.
- Otherwise You MUST call `show_last_measurement`. If none exists or the latest is not a diode, ask the user to insert the part (two legs in two different holes) and press TEST, then call `show_last_measurement` again (the server logs continuously; no waiting). You SHOULD check `age_s` so the record is the part just tested.
- You MUST confirm `type` is exactly a single-diode screen (`Diode`). If it is a Zener / `Voltage Regulator Diode`, stop and say this skill does not judge Zeners (different screen, Vext, unknown test current). If it is a two-diode screen, an `Unknown/No Component`, or any other type, stop and report the measured type.
- If the record carries `plausibility: {ok:false}`, or all values are 0, the detection is not trustworthy: report the `reason`, ask the user to reseat the part, and do NOT run a verdict.
- If the record carries an `interpretation` block, You MUST read it before judging (no diode interpreter exists yet, so it is usually absent; the table above then applies).
- If the user has just stated the part number, You MUST record it with `lcr-p1` `set_part_number`.

### 2. Record the values

- You MUST record `type`, `pins`, `Vf` (mV), `Ir` **as shown and as physical** (×10), and `Cap` (noting it is an artefact). Keep the numbers exactly as returned; show the correction explicitly.
- If `Vf` is above ~1200 mV (shown in V), the part is not a single signal / rectifier / Schottky / germanium junction at 6 mA (an LED, a series pair, or something else): report it as **inconsistent** with the declared diode and stop judging the other fields.
- You SHOULD suggest taking 2–3 readings: a healthy diode is repeatable on Vf (1N5817: 254–263 mV over several readings). Leakage moves more (1N5817: 64–99 nA shown), because it is temperature-sensitive and handling warms the part; let it cool before retesting.

### 3. Determine the expected family

- You MUST determine the expected family of `part_number`: **germanium** (1N34A, 1N60, 1N270, OA90/OA91/OA95, D9x, AA-series), **silicon PN** (1N4148, 1N914, 1N400x, BAV/BAW signal diodes), or **Schottky** (1N5817–19, BAT41/42/43/46/85, 1N5711, SB-series). Name the source: datasheet text, or "general knowledge, unverified" for a well-known part.
- If the family itself is unclear (an unfamiliar marking), get it from the datasheet (step 4) before judging.

### 4. Obtain datasheet numbers (only when a number is used)

Many jellybean diodes need no datasheet: the family signature (step 5) is the check. When you do use a
specific Vf or IR spec (e.g. "1N4148 VF max at 5 mA"), get it in this order; stop at the first that yields it:

- **1. Local PDF in `datasheet_dir`**: search for a file whose name contains the part number (case-insensitive; also try sibling numbers on the same datasheet, e.g. "1N5817-19", "1N4001-07", "1N914/1N4148"). If a `.txt` extract sits next to the PDF, read it. Otherwise extract the text and save it as that `.txt` (git-ignored) so the next check reads it: `uv run --no-project --with pymupdf python -c "import pymupdf,sys; p=sys.argv[1]; t='\n'.join(x.get_text() for x in pymupdf.open(p)).replace('\u2212','-'); open(p.rsplit('.',1)[0]+'.txt','w',encoding='utf-8').write(t)" <pdf>`. Read the whole electrical-characteristics table, not one keyword: a row's label can differ from its symbol (MPF4393's VGS(off) row reads "Gate Source Voltage … VGS"), and a table covering several grades interleaves their columns. Do NOT fetch a PDF with `web_fetch`; it cannot read PDFs.
- **2. datasheets.md by part number**: `get_unified_datasheet(part_number=..., section="electrical_characteristics", fields="min,typ,max,unit,source")`. `source` carries the excerpt with the test conditions (`_source` only carries an id). Rows are BETA LLM output (`review: unchecked`): You MUST take the test conditions from the excerpt or the PDF, and trust the PDF if they disagree. If the part is found but VF or IR is missing, go on to step 4.
- **3. datasheets.md fallback, only when step 2 returns "No component found"**: `search_component(part_number)`. You MUST keep only hits whose `category` matches the family (it matches substrings, e.g. "J201" returns jumpers and resistors). Prefer a public record that has an `electrical_characteristics` section. A private hit is a clone of a public record, often without electrical rows: follow its `public_component_uuid` (from `list_library`) and query that uuid. A variant or sibling of the declared part is a substitute: You MUST name it as such in the verdict. Then `get_unified_datasheet(component_uuid=..., section="electrical_characteristics", fields="min,typ,max,unit,source")`, or `get_pdf_datasheet(component_uuid=...)` for the PDF. You MUST NOT call `search_component` before step 2: it shows the user's private clone instead of the public record and loses the specs.
  For a diode, take I_F for VF and V_R and temperature for IR from the excerpt. Step 3 matters for 1N34A: step 2 misses it, while `search_component` finds the public "1N34A TR" (Central Semiconductor) with VF and IR rows.
- **3b. Import from DigiKey (automatic, no confirmation)**: when step 3 finds no catalogue record but `search_component` returns a `digikey_components` hit for the part, call `add_to_library(part_number, manufacturer, datasheet_url)` with that hit (prefix `https:` when the URL starts with `//`). Prefer onsemi, then Central, Diotec last. Then `get_pdf_datasheet` gives the PDF at once, and `wait_for_extraction(private uuid, until="parameters")` (repeat while `extracting`) gives the electrical rows.  Prefer `batch_import(parts=[...], dry_run=true)` as the resolver: it finds distributor datasheets `search_component` misses and shows the quota cost (one unit per digitised datasheet, 100 public per month); check the resolved manufacturer and category before importing (false family matches exist). For a `defer` row, web-search a direct PDF link and use `batch_attach_datasheet`. If `get_pdf_datasheet` then returns 404, GET the distributor `datasheet_url` directly and check the file starts with `%PDF`. Full rules: `component-conformance` steering, step 3b.
- **4. If none yields the spec and the number matters**, You MUST do both, then stop and wait: (1) web-search the official manufacturer datasheet URL(s) and show them; (2) ask the user to download it and drop it into `datasheet_dir`, giving the exact path, noting downloads are blocked and datasheets are not shipped.
- You MUST NOT invent datasheet values, because a fabricated range gives a false verdict. Every number traces to datasheet text actually read (name the source), or is labelled "general knowledge, unverified".
- **Match the conditions.** VF is often specified at a current far from the tester's ~6 mA (1N400x at 1 A, 1N5817 at 0.1–1 A). You MUST NOT compare the tester's Vf to a VF at a very different current as if conditions matched; Vf rises with current, so the tester reads well below such a spec. IR is usually a **maximum** at a higher V_R (e.g. rated reverse voltage) and often at 25 °C and 100 °C; the tester's ~4.7 V gives less leakage than at rated V_R. A datasheet IR max is an upper bound, not an expected value.

### 5. Judge

#### 5a. Declared germanium (primary purpose)

Germanium signature, from the user's field rule (bench doc §1.6, verbatim there): a **real** germanium
shows Vf in the 200's mV (want below 300 mV), no capacitance, and around 1 µA of leakage; a **fake**
shows Vf in the 300's mV or more, often shows capacitance, and only nA of leakage. **No leakage is
clearly "not germanium".**

Apply it with the ÷10 made explicit. Leakage bands, on the **shown** value (physical = ×10):

| Ir shown | Ir physical | Reading for a declared germanium |
|---|---|---|
| 0 to < ~50 nA | < ~0.5 µA | **Too little leakage** for germanium (silicon-like or small Schottky). Covers the user's fake example "46 nA" whether that figure was a screen value or a physical one. |
| ~50 to ~100 nA | ~0.5 to ~1 µA | **Ambiguous**: the low end for germanium and also where a power Schottky sits (1N5817: 64–99 nA shown). |
| ≥ ~100 nA, up to the ~1050 nA ceiling | ≥ ~1 µA (ceiling ≈ ≥ 10 µA) | **Clear leakage**, as germanium should show. Covers the user's "around 1 µA" whether that figure was physical (~100 nA shown) or a screen value (~1000 nA shown). |

Decision, in this order (first match wins):

1. **Vf ≥ ~550 mV** → **inconsistent**: a silicon PN junction (~600–700 mV at 6 mA), i.e. a silicon diode relabelled as germanium.
2. **Leakage too little** (shown < ~50 nA, including `Ir 0`) → **inconsistent**: not germanium, whatever the Vf. This is the decisive tell. A non-zero `Cap` corroborates.
3. **Vf < 300 mV and clear leakage** → **consistent** with germanium. No/low `Cap` corroborates; a non-zero `Cap` alone does not overturn it (artefact), but mention it.
4. **Vf < 300 mV and ambiguous leakage** → **borderline-consistent**, and You MUST say the tester cannot fully separate a germanium from a Schottky relabelled as germanium here: both give a low Vf and sub-µA leakage. Retest after the part has cooled, and compare with a known-good germanium if the user has one. (Do not use `Cap` to break the tie — on hardware it did not separate real from fake.)
5. **Vf 300 to ~550 mV and clear leakage** → **borderline-consistent**: high for the field rule but germanium Vf rises with current and the FNIRSI is uncalibrated; a Schottky is also possible.
6. **Vf 300 to ~550 mV and ambiguous leakage** → **inconsistent / likely fake**: this matches the fake signature of the field rule (300's mV, nA-level leakage). The verdict rests on Vf and leakage, not on `Cap`.

The ~50 / ~100 nA shown boundaries and the ~550 mV silicon boundary are this skill's operating
thresholds derived from the field rule and the bench facts, not datasheet limits; say so when a reading
sits near one of them. The project has no germanium reference reading of its own in the bench docs, so
the germanium `Cap` expectation rests on the user's rule ("on many testers") only.

#### 5b. Declared silicon PN or Schottky

- **Vf** at ~6 mA, compared with the family band (general knowledge, unverified, unless a datasheet value at a comparable current was read): silicon PN ~0.6–0.75 V (bench anchors: 1N4007 636 mV, 1N4001 682 mV); Schottky ~0.2–0.4 V (bench anchor: 1N5817 262–265 mV; small-signal Schottkys such as BAT85 / 1N5711 sit higher in that band). A Vf in the wrong family's band is **inconsistent** (e.g. a "1N5817" at 650 mV is a silicon diode). A Vf a little outside the band (~10 %) is **borderline-consistent**, explained by the uncalibrated tester and temperature.
- **Leakage**: silicon PN shows near-zero leakage at ~4.7 V (1N4001: ~4 nA shown → ~40 nA physical; bench doc §2.4: "nA" range for a 1N4007). Clear µA-level leakage on a silicon part is **inconsistent** (leaky or damaged), and a reading at the ceiling is suspect: retest. Schottky leakage depends strongly on die size (a 1 A 1N5817 leaks ~0.5–1 µA physical, a small-signal Schottky much less), so judge it only against a datasheet IR max (an upper bound at higher V_R), or treat it as context.
- A declared Schottky whose Vf is below 300 mV and whose leakage is high is not distinguishable from a germanium on this tester; that is not an inconsistency for a Schottky.

#### 5c. Overall

- Classify overall as **consistent**, **borderline-consistent** (minor deviation fully explained by test-condition difference or tester tolerance), or **inconsistent** (a value that cannot be reconciled with the declared family/spec).
- You MUST NOT use `Cap` as a criterion on its own, and MUST NOT judge pin order.

### 6. Report

- You MUST show, per judged parameter: the measured value with the FNIRSI condition (Vf at ~6 mA; Ir at ~4.7 V reverse, **shown and physical**), the expectation (family band or datasheet value with its condition, and its source), and a per-parameter judgement. Show `Cap` with the word "artefact".
- You MUST state the overall verdict and the reasoning behind every borderline/inconsistent call, naming the condition difference or the threshold involved.
- For a declared germanium, You MUST say which of the six decision rules fired, and when rule 4 fired, state the germanium-vs-Schottky limitation.
- You MUST include the limitation plainly: the FNIRSI tests at a single bias (one forward current ~6 mA, one reverse voltage ~4.7 V), so "consistent" means not obviously wrong, NOT proven genuine; proof needs multi-point curve tracing (Vf vs I_F, IR vs V_R and temperature) or decapping.
- You MUST cite the datasheet source (filename and manufacturer, or datasheets.md uuid), or say the comparison used the field rule / unverified general knowledge.
- You MAY offer a component card (via `lcr-p1` `draw_measurement`, shown with your `create_artifact` tool, kind `svg`); do not redraw one already shown by `show_last_measurement`. You MUST NOT replace the textual verdict with it.

## Worked examples

- **1N5817 declared, consistent Schottky** — Vf 260 mV, Ir 64 nA shown → ~0.64 µA physical, Cap 5 pF (artefact). Vf is in the Schottky band at ~6.3 mA (bench anchor 262–265 mV); leakage is plausible for a 1 A Schottky at ~4.7 V. Verdict **consistent**, with the single-bias limitation. It is not "germanium": it is declared Schottky and matches that family, and its leakage is sub-µA.
- **Same reading declared 1N34A** — Vf 260 mV < 300, leakage 64 nA shown (~0.64 µA physical) is in the ambiguous band → rule 4, **borderline-consistent**: the tester cannot tell this germanium claim from a relabelled Schottky; the 5 pF `Cap` leans toward fake. Say so, suggest a cooled retest and a comparison with a known-good germanium.
- **1N4001 declared, consistent silicon** — Vf 682 mV, Ir ~4 nA shown → ~40 nA physical, Cap 11 pF (artefact). Silicon band, near-zero leakage. Verdict **consistent**.
- **Silicon sold as 1N60** — the same 1N4001-like reading (Vf 682 mV, ~4 nA shown) declared 1N60 → rule 1 (and rule 2): **inconsistent**, a silicon diode relabelled as germanium.
- **Real germanium (constructed from the field rule)** — declared 1N34A, Vf 240 mV, Ir 150 nA shown → ~1.5 µA physical, Cap 0 → rule 3, **consistent** with germanium; no `Cap` corroborates.
- **Fake germanium (real hardware, ids 24 & 25)** — declared 1N34A, Vf 411 and 415 mV, Ir 5.1 and 7.2 nA shown → ~51–72 nA physical, Cap 8 pF → rule 6 (Vf in the 400's with near-ambiguous/low leakage) and rule 2 (far too little leakage for germanium): **inconsistent / fake**, confirmed by the user as fake. The decisive signals are Vf (400's, not the 200's of real germanium) and leakage ~100× lower than a real specimen; the 8 pF `Cap` is NOT a discriminator here (the real one below reads *less*).
- **Real germanium (real hardware, id 26, reference specimen)** — declared 1N34A, Vf 277 mV (< 300 ✓), Ir 809 nA shown → **~8.1 µA physical**, Cap 5 pF → rule 3, **consistent** with germanium: low Vf and clear µA-level leakage. Note the `Cap` (5 pF) is *lower* than the fakes' 8 pF, the opposite of the field rule's "fake shows capacitance" — which is exactly why `Cap` is not used as a criterion.
- **Germanium at the ceiling** — declared OA91, Vf 220 mV, Ir ~1050 nA shown → leakage ≥ ~10 µA physical, not quantified. Rule 3, **consistent** with germanium, noting that the ceiling is a lower bound and that a damaged diode would also read high leakage.

## Troubleshooting

- **"Unknown/No Component"**: bad contact (it is not stored in the history). Ask the user to reseat the diode (two legs in two different holes), press the clamp down firmly, and retest.
- **Stale measurement**: if `age_s` is large, ask the user to press TEST and call `show_last_measurement` again.
- **Zener / `Voltage Regulator Diode` screen**: out of scope; stop. A Zener tested in normal mode may appear as a `Diode` with a silicon-like Vf; the declared part (e.g. 1N4733A) tells you, and this skill then stops too.
- **Two-diode screen** (Vf1, Vf2, no Ir, no Cap): out of scope; the leakage check is impossible. Ask the user to test a single diode.
- **Leakage drifting between readings**: leakage rises steeply with temperature (germanium most). Let the part cool, avoid holding it, and retest; judge on the settled value.
- **`Ir 0` on a declared germanium**: near-zero leakage, i.e. not germanium (rule 2). Retest once to rule out a contact issue before calling it.
