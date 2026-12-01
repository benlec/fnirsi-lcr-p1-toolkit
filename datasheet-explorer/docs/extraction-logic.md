# What `extract_curve` should look for, per component type

This is the target of the extraction: for each kind of component the FNIRSI LCR-P1 can detect,
what the tester measures, and — when a datasheet curve is needed to judge that measurement — which
figure the extractor should find in the PDF.

Why a curve is needed only sometimes: the tester reads a value at **one low-current bias point**.
When the datasheet specifies the same quantity at a nearby condition, a plain number comparison is
enough. A curve is only worth extracting when the tester's bias differs from the datasheet's spec
condition in a way the curve bridges (e.g. hFE read at ~2 mA vs specified at 1 mA or 150 mA). See
`extract_curve-known-limitations.md` for current accuracy and open issues.

## Target table

| Component Type | Example | Data Provided by LCR-P1 | What we are looking for in the PDF | Needed tool |
|---|---|---|---|---|
| Diode | 1N4148, 1N5817 | `Vf` forward voltage, `Ir` reverse current (shown ÷10 of the true value), `Cap` (a pulse artefact, not junction capacitance) | The datasheet's `Vf` value with its test current I_F. The **V_F vs I_F** curve when the tester's current and the datasheet's I_F differ. | **number check** via `get_unified_datasheet` (datasheets.md MCP); `extract_curve` for the V_F vs I_F curve |
| Zener | BZX55C5V1 | `Vext` breakdown voltage (the test current used is not exposed) | The datasheet's nominal `Vz` and its tolerance. No usable figure: the operating point on the knee is unknown, so a V_Z–I_Z curve cannot be placed. | **number check** via `get_unified_datasheet` (datasheets.md MCP) |
| Transistor NPN | 2N2222, 2N5089, BC547 | `hFE` current gain, `Ube` base-emitter voltage, `Ie` emitter current (tracks gain) | The **hFE vs I_C** curve. If it is absolute (Y axis in gain units) read the expected gain at the tester's current; if it is normalized (Y axis a multiplier around 1) it gives only the shape and must be combined with the datasheet's specced hFE value. | **`extract_curve`** (this MCP) + the datasheet's specced `hFE` when the curve is normalized |
| Transistor PNP | 2N3906, BC557 | `hFE` current gain, `Ube` base-emitter voltage, `Ie` emitter current | The **hFE vs I_C** curve — same as NPN; the datasheet axes carry negative Ic/Vbe, the figure and logic are identical. | **`extract_curve`** (this MCP) + the datasheet's specced `hFE` when the curve is normalized |
| JFET (N / P) | 2N5457, MPF4393, J201 | `Id` and `Vg` at self-bias, `Vg` at pinch-off (its `Id` is a hard-coded 0, not a reading), `Idss` (shown ÷10 above 1 mA) | The **transfer curve I_D vs V_GS**. Idss and Vgs(off) sit on it together, so it catches a part that passes each spec separately yet is off the curve. | **`extract_curve`** (this MCP) |
| MOSFET (enh.) | BS170, 2N7000 | `Vg` gate voltage at turn-on (a single-point proxy for Vth, not a measured threshold), `Rds` on-resistance, `Cg` gate capacitance | The datasheet's `Vth` value and the `Rds(on) vs V_GS` curve, because the tester's Rds is read at a lower V_GS than datasheets usually spec. | **number check** via `get_unified_datasheet` (datasheets.md MCP); `extract_curve` for the Rds(on) vs V_GS curve |
| Resistor | — | `R` resistance value | The datasheet / marking nominal value and tolerance. No figure. | **number check** (value vs tolerance band) |
| Capacitor | — | `Cap` capacitance, `ESR`, `Vloss` | The datasheet / marking nominal value and tolerance. No figure. | **number check** (value vs tolerance band) |
| Inductor | — | `L` inductance value | The datasheet / marking nominal value and tolerance. No figure. | **number check** (value vs tolerance band) |

## Reading the "What we are looking for" column

- **"hFE vs I_C"**, **"I_D vs V_GS"**, **"Rds(on) vs V_GS"**, **"V_F vs I_F"** are the exact figure
  types the extractor targets. Figures are identified by their caption text (`list_figures`).
- **"Nothing"** means the conformance check for that type is a number comparison against the
  datasheet min/typ/max, carried out with the tester's condition caveat — no PDF curve is read.
- Every curve is the manufacturer's **TYPICAL** part, so placing a reading on it is an indicator,
  never a proof of authenticity. That limitation is inherent and stated with every result.

## The "number check" — what it is and where the spec comes from

A **number check** = take the single value the tester gives (e.g. Zener Vz, diode Vf, a resistor's
R) and ask whether it falls inside the range the datasheet promises for the declared part. One
measured value against one datasheet band. No curve.

The spec range is **not** recalled from memory. It is read from a datasheet, in this order; stop at
the first that yields the field:

1. **A datasheet PDF in `datasheets/`** (or its `.txt` extract) — the real datasheet, with its
   test conditions. Read it with a `uv run --with pymupdf` text extract, saved as a `.txt` next to
   the PDF.
2. **`get_unified_datasheet` (datasheets.md MCP)** by part number — the structured,
   cross-manufacturer parse: min/typ/max with a `source` excerpt carrying the test condition. It
   is BETA; trust the PDF over it. When it returns "No component found", `search_component` is the
   filtered fallback, and `get_pdf_datasheet` gives a hit's PDF.
3. **Web search + ask the user to drop the PDF** into `datasheets/`.
4. **General knowledge, explicitly labelled "unverified"** — last resort only, and it MUST be
   labelled as such in the verdict. Never present a remembered number as a datasheet fact.

The full rules (category filter, private clones, substitutes) are in the `component-conformance`
steering, "Lookup order".

### Worked example and its lesson (measurement #19, a Zener)
Tester read **Vz = 5.29 V**, declared 1N4733A (a ~5.1 V ±5% Zener, Izt 49 mA). 5.29 V sits inside
4.85–5.36 V, so it looks consistent. But two things must be stated honestly:
- The 5.29 V was measured at the tester's **undisclosed low current**, while the band is specified at
  Izt = 49 mA. Vz rises with current, so this is a comparison across conditions — hence "weakly
  constrained" (the Zener row in the table).
- When this was first done, the 5.1 V / ±5% / Izt figures came from **memory**, and 1N4733A is **not
  in datasheets.md** (`get_unified_datasheet` and the REST `part_number=` lookup both return nothing).
  So the only honest status is "general knowledge, unverified" (source step 4) until a 1N4733A
  datasheet is dropped into `datasheets/` (step 1). This is why the source chain above exists: the
  common failure is not a missing tool, it is a part no database carries.

### Why we do not build our own number-extraction tool
datasheets.md already parses datasheet tables into structured fields (`get_unified_datasheet`).
Re-implementing a per-vendor Vz/Izt/tolerance parser would duplicate that and be brittle. This MCP's
unique job is **curves** (`extract_curve`), which datasheets.md does not provide. Keep the boundary:
numbers come from datasheets.md, curves come from here.

## Consequence for the extractor

Curve extraction only needs to be good for the rows that ask for a curve: **NPN, PNP, and JFET**
(and MOSFET only in the narrow like-for-like case). Those are what the bench test exercises. The
"Nothing" rows never call `extract_curve`.
